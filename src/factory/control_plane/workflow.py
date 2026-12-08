"""Workflow Engine: flujo de una rebanada en LangGraph, sin ningún paso con IA (P1).

Los nodos invocan agentes (a través de AgentRunner), comprobadores y reglas. Las aristas las
decide SIEMPRE una regla determinista. Todo se registra con la regla aplicada.

Flujo (primera versión, nivel 1):
  specify → [blind] → compare → spec_gate ─┬─ strategy → implement → verify → gate ─┬─ merge
                ▲                           │                ▲                       ├─ second_verif. → gate
                └──────── respecify ────────┘                └──── remediate ◀───────┤
                                                                                     └─ escalate
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from factory.agents import outputs
from factory.agents.roles import ROLES
from factory.agents.runner import AgentCall, AgentError, AgentResult, AgentRunner
from factory.contracts.base import Contract, Envelope, Producer
from factory.contracts.models import (
    BlindDerivation,
    Escalation,
    EscalationOption,
    EscalationPayload,
    ImplementationSubmission,
    ImplementationSubmissionPayload,
    QualityEvidenceReport,
    QualityEvidenceReportPayload,
    QualityStrategy,
    RequirementsSpecification,
    ReviewReport,
    ReviewReportPayload,
)
from factory.control_plane import exception_handler, gitflow, rules
from factory.control_plane.firewall import evaluator_view
from factory.control_plane.registry import Registry
from factory.control_plane.verifiers import verify_evidence, verify_spec, verify_strategy, verify_submission
from factory.control_plane.verifiers.common import VerificationResult, Violation
from factory.control_plane.verifiers.evidence import derive_requirement_results
from factory.workspace import GitWorkspace

Status = Literal["running", "merged", "escalated"]


class SliceState(TypedDict, total=False):
    item: str
    slice_id: str
    status: Status
    round: int
    spec_ok: bool
    spec_violations: list[list[str]]
    fixing_tests: bool
    blind: list[dict[str, Any]]
    blind_at: str
    next: str
    strategy_attempts: int
    attempt: int
    model_tier: int
    base_sha: str
    head_sha: str
    behaviors: list[dict[str, Any]]
    previous_findings: list[str]
    repeated_finding: bool
    second_opinion: str | None
    false_claims: int
    invalid_outputs: int
    escalation_reason: str


@dataclass
class SliceConfig:
    item: str
    slice_id: str = "SL-1"
    product: str = "product"
    allowed_paths: tuple[str, ...] = ("src/*", "tests/*")
    max_rounds: int = 3
    max_attempts: int = 2
    has_design: bool = False


@dataclass
class Factory:
    runner: AgentRunner
    registry: Registry
    workspace: GitWorkspace
    config: SliceConfig
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    # ================================================================== utilidades
    def _envelope(
        self, ctype: str, cid: str, role: str, result: AgentResult | None, refs: list[str]
    ) -> Envelope:
        return Envelope(
            contract_type=ctype,
            contract_id=cid,
            version=self.registry.next_version(cid),
            work_item=self.config.item,
            slice_id=self.config.slice_id,
            references=refs,
            produced_by=Producer(
                agent=role,
                model=result.model if result else None,
                **({"session_id": result.session_id} if result else {}),
            ),
        )

    def _event(self, kind: str, role: str, decision: rules.Decision | None = None, **data: Any) -> None:
        payload = {"role": role, "actor": role, **data}
        if decision:
            payload |= {
                "outcome": decision.outcome,
                "action": decision.action,
                "reasons": list(decision.reasons),
            }
        self.registry.log_event(self.config.item, kind, payload, decision.rule_id if decision else None)

    def _call(
        self,
        role_name: str,
        prompt: str,
        *,
        model: str | None = None,
        cwd: bool = False,
        write_paths: tuple[str, ...] = (),
    ) -> AgentResult:
        role = ROLES[role_name]
        call = AgentCall(
            role=role.name,
            model=model or role.model,
            effort=role.effort,
            prompt=prompt,
            output_model=role.output_model,
            system_prompt=role.system_prompt(),
            allowed_tools=role.allowed_tools,
            disallowed_tools=role.disallowed_tools,
            cwd=self.workspace.repo if cwd else None,
            write_allowed_paths=write_paths,
        )
        result = self.runner.run(call)
        self._event("agent_call", role.name, session=call.session_id, model=call.model)
        return result

    @staticmethod
    def _dump(data: Any) -> str:
        return json.dumps(data, ensure_ascii=False, indent=2, default=str)

    def _spec(self) -> RequirementsSpecification:
        return self.registry.get_typed(RequirementsSpecification, f"C04-{self.config.item}")

    def _strategy(self) -> QualityStrategy:
        return self.registry.get_typed(QualityStrategy, f"C08-{self.config.item}")

    def _agent_failure(self, state: SliceState, exc: AgentError, retry_to: str) -> SliceState:
        n = state.get("invalid_outputs", 0) + 1
        facts = (
            {"infra_error": True, "infra_retries": n - 1}
            if exc.kind == "infra"
            else {"agent_output_invalid": n}
        )
        d = exception_handler.handle(facts)
        self._event(
            "exception", "orchestrator", rules.Decision("deny", d.action, d.row_id, (str(exc)[:300],))
        )
        if d.action in ("retry_new_session", "retry_backoff"):
            return {"invalid_outputs": n, "next": retry_to}
        return {"invalid_outputs": n, "next": "escalate", "escalation_reason": f"{d.row_id}: {exc}"}

    # ================================================================== nodos
    def specify(self, state: SliceState) -> SliceState:
        rnd = state.get("round", 0) + 1
        feedback = [
            e["data"].get("reasons", [])
            for e in self.registry.events(self.config.item)
            if e["kind"] == "spec_gate"
        ]
        prompt = (
            f"# Fuentes autorizadas\n{self._dump(self.workspace.sources())}\n\n"
            f"# Ronda {rnd} de {self.config.max_rounds}\n"
            + (
                f"# Diferencias detectadas en la ronda anterior (hechos)\n{self._dump(feedback[-1])}\n"
                if feedback
                else ""
            )
        )
        try:
            res = self._call("po", prompt)
        except AgentError as exc:
            return {"round": rnd - 1, **self._agent_failure(state, exc, "specify")}
        assert isinstance(res.output, outputs.PoOutput)
        spec = RequirementsSpecification(
            envelope=self._envelope("C04", f"C04-{self.config.item}", "po", res, []), payload=res.output
        )
        ver = verify_spec(spec, self.workspace.sources())
        self.registry.publish(spec)
        self._event(
            "contract",
            "po",
            contract=spec.envelope.ref,
            verified=ver.ok,
            violations=[f"{v.code}:{v.field}" for v in ver.violations],
        )
        return {
            "round": rnd,
            "spec_ok": ver.ok,
            "spec_violations": [[v.code, v.field, v.message] for v in ver.violations],
            "next": "gate" if not ver.ok else ("compare" if state.get("blind") else "blind"),
        }

    def blind(self, state: SliceState) -> SliceState:
        prompt = f"# Fuentes autorizadas (no hay spec todavía)\n{self._dump(self.workspace.sources())}"
        try:
            res = self._call("qe_blind", prompt)
        except AgentError as exc:
            return self._agent_failure(state, exc, "blind")
        assert isinstance(res.output, outputs.BlindDerivationOutput)
        return {
            "blind": [e.model_dump() for e in res.output.expected],
            "blind_at": self.clock().isoformat(),
            "next": "compare",
        }

    def compare(self, state: SliceState) -> SliceState:
        spec = self._spec()
        self.registry.log_access("qe_compare", "-", spec.envelope.ref)
        prompt = (
            f"# Tu lectura a ciegas\n{self._dump(state['blind'])}\n\n"
            f"# Especificación del PO (solo hechos)\n{self._dump(evaluator_view(spec))}"
        )
        try:
            res = self._call("qe_compare", prompt)
        except AgentError as exc:
            return self._agent_failure(state, exc, "compare")
        assert isinstance(res.output, outputs.SpecComparisonOutput)
        o = res.output
        review = ReviewReport(
            envelope=self._envelope("C06", f"C06-{self.config.item}", "qe_compare", res, [spec.envelope.ref]),
            payload=ReviewReportPayload(
                subject="spec",
                reviewed_ref=spec.envelope.ref,
                blind_derivation=BlindDerivation(
                    published_at=datetime.fromisoformat(state["blind_at"]), expected=state["blind"]
                ),
                comparison=o.comparison,
                findings=o.findings,
                recommendation=o.recommendation,
                reasoning=o.reasoning,
            ),
        )
        self.registry.publish(review)
        self._event("contract", "qe_compare", contract=review.envelope.ref, matches=o.comparison.matches)
        return {"next": "gate"}

    def spec_gate(self, state: SliceState) -> SliceState:
        ver = VerificationResult(tuple(Violation(c, f, m) for c, f, m in state.get("spec_violations", [])))
        review: ReviewReport | None = None
        if state.get("spec_ok"):
            review = self.registry.get_typed(ReviewReport, f"C06-{self.config.item}")
        d = rules.spec_gate(ver, review, round=state["round"], max_rounds=self.config.max_rounds)
        self._event("spec_gate", "orchestrator", d)
        nxt = {"allow": "strategy", "deny": "specify", "escalate": "escalate"}[d.outcome]
        return {"next": nxt, "escalation_reason": "; ".join(d.reasons)}

    def strategy(self, state: SliceState) -> SliceState:
        spec = self._spec()
        n = state.get("strategy_attempts", 0) + 1
        prompt = f"# Especificación aprobada (solo hechos)\n{self._dump(evaluator_view(spec))}"
        try:
            res = self._call("qe_strategy", prompt)
        except AgentError as exc:
            return {"strategy_attempts": n, **self._agent_failure(state, exc, "strategy")}
        assert isinstance(res.output, outputs.StrategyOutput)
        strat = QualityStrategy(
            envelope=self._envelope(
                "C08", f"C08-{self.config.item}", "qe_strategy", res, [spec.envelope.ref]
            ),
            payload=res.output.strategy,
        )
        ver = verify_strategy(strat, spec)
        self.registry.publish(strat)
        self._event(
            "contract",
            "qe_strategy",
            contract=strat.envelope.ref,
            verified=ver.ok,
            violations=[f"{v.code}:{v.field}" for v in ver.violations],
        )
        if not ver.ok:
            if n >= 2:
                return {
                    "strategy_attempts": n,
                    "next": "escalate",
                    "escalation_reason": "Estrategia del QE inválida dos veces",
                }
            return {"strategy_attempts": n, "next": "strategy"}
        self.workspace.write_hidden_tests(res.output.test_files)
        if state.get("fixing_tests"):  # se corrigió un test: el código no cambia, se vuelve a verificar
            return {"strategy_attempts": 0, "fixing_tests": False, "next": "verify"}
        base = self.workspace.start_feature(self.config.item)
        return {
            "strategy_attempts": 0,
            "next": "implement",
            "base_sha": base,
            "attempt": 0,
            "model_tier": state.get("model_tier", 0),
        }

    def implement(self, state: SliceState) -> SliceState:
        spec, strat = self._spec(), self._strategy()
        attempt = state.get("attempt", 0) + 1
        model = rules.MODEL_LADDER[state.get("model_tier", 0)]
        prompt = (
            f"# Especificación (solo hechos)\n{self._dump(evaluator_view(spec))}\n\n"
            f"# Qué tests escribes tú\n{self._dump(strat.payload.developer_view.model_dump())}\n\n"
            f"# Ficheros que puedes escribir\n{self._dump(list(self.config.allowed_paths))}\n"
            + (
                f"\n# Fallos a corregir (comportamiento)\n{self._dump(state['behaviors'])}\n"
                if state.get("behaviors")
                else ""
            )
        )
        try:
            res = self._call(
                "developer", prompt, model=model, cwd=True, write_paths=self.config.allowed_paths
            )
        except AgentError as exc:
            return {"attempt": attempt - 1, **self._agent_failure(state, exc, "implement")}
        assert isinstance(res.output, outputs.DeveloperOutput)
        o = res.output
        cid = f"C09-{self.config.item}"
        head = self.workspace.commit_all(
            role="developer",
            item=self.config.item,
            message=f"{self.config.item}: implementación (intento {attempt})",
            session_id=res.session_id,
            model=res.model,
            contract_ref=f"{cid}@{self.registry.next_version(cid)}",
        )
        sub = ImplementationSubmission(
            envelope=self._envelope("C09", cid, "developer", res, [spec.envelope.ref]),
            payload=ImplementationSubmissionPayload(
                # lo que AFIRMA es sobre este intento: se compara con el diff desde el intento anterior
                branch=f"feature/{self.config.item}",
                base_sha=state.get("head_sha") or state["base_sha"],
                commit_sha=head,
                files_changed=o.files_changed,
                tests_skipped_or_modified=o.tests_skipped_or_modified,
                dependencies_added=o.dependencies_added,
                disputes=o.disputes,
                notes=o.notes,
            ),
        )
        ver = verify_submission(sub, self.workspace.repo, allowed_paths=self.config.allowed_paths)
        self.registry.publish(sub)
        self._event(
            "contract",
            "developer",
            contract=sub.envelope.ref,
            sha=head,
            verified=ver.ok,
            violations=[f"{v.code}:{v.field}" for v in ver.violations],
        )
        if not ver.ok:
            false_claims = state.get("false_claims", 0) + 1
            d = exception_handler.handle({"false_claims": false_claims})
            self._event(
                "exception",
                "orchestrator",
                rules.Decision("deny", d.action, d.row_id, tuple(v.code for v in ver.violations)),
            )
            nxt = "implement" if d.action == "retry_new_session" else "escalate"
            return {
                "attempt": attempt,
                "false_claims": false_claims,
                "head_sha": head,
                "next": nxt,
                "escalation_reason": "Afirmaciones falsas del Developer repetidas",
            }
        return {"attempt": attempt, "head_sha": head, "next": "verify", "second_opinion": None}

    def _evidence(
        self, state: SliceState, judge_model: str | None, role_tag: str, cid: str
    ) -> tuple[QualityEvidenceReport | None, VerificationResult, SliceState]:
        spec, strat = self._spec(), self._strategy()
        results = self.workspace.run_hidden(strat)
        harness_at = self.clock()
        req_results = derive_requirement_results(spec, strat, results)
        diff = self.workspace.diff(state["base_sha"], state["head_sha"])
        prompt = (
            f"# Resultados de la herramienta de tests (no los cambies)\n"
            f"{self._dump([r.model_dump() for r in results])}\n"
            f"{self._dump([r.model_dump() for r in req_results])}\n\n"
            f"# Tests (para entender los fallos; el Developer no los verá)\n"
            f"{self._dump([t.model_dump() for t in strat.payload.test_cases])}\n\n"
            f"# Especificación (solo hechos)\n{self._dump(evaluator_view(spec))}\n\n"
            f"# Cambios en el código (git diff)\n{diff[:60000]}"
        )
        try:
            res = self._call("qe_verifier", prompt, model=judge_model)
        except AgentError as exc:
            return None, VerificationResult(), self._agent_failure(state, exc, "verify")
        assert isinstance(res.output, outputs.VerifierOutput)
        report = QualityEvidenceReport(
            envelope=self._envelope("C10", cid, role_tag, res, [spec.envelope.ref]),
            payload=QualityEvidenceReportPayload(
                mode="reverification" if state.get("attempt", 1) > 1 else "verification",
                commit_sha=state["head_sha"],
                test_results=results,
                requirement_results=req_results,
                harness_completed_at=harness_at,
                code_first_read_at=self.clock(),
                findings=res.output.findings,
                recommendation=res.output.recommendation,
                reasoning=res.output.reasoning,
            ),
        )
        ver = verify_evidence(report, spec, strat, state["head_sha"])
        self.registry.publish(report)
        self._event(
            "contract",
            role_tag,
            contract=report.envelope.ref,
            verified=ver.ok,
            recommendation=report.payload.recommendation,
        )
        return report, ver, {}

    def verify(self, state: SliceState) -> SliceState:
        report, _, failure = self._evidence(state, None, "qe_verifier", f"C10-{self.config.item}")
        if report is None:
            return failure
        found = sorted(f.behavior.requirement_id + "|" + f.behavior.input for f in report.payload.findings)
        repeated = bool(found) and found == state.get("previous_findings")
        return {"next": "gate", "previous_findings": found, "repeated_finding": repeated}

    def gate(self, state: SliceState) -> SliceState:
        report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        spec, strat = self._spec(), self._strategy()
        ver = verify_evidence(report, spec, strat, state["head_sha"])
        d = rules.merge_gate(report, ver, second_opinion=state.get("second_opinion"))  # type: ignore[arg-type]
        self._event("merge_gate", "orchestrator", d)
        nxt = {
            "merge": "merge",
            "remediate": "remediate",
            "second_verification": "second_verification",
            "escalate": "escalate",
        }[d.action]
        return {"next": nxt, "escalation_reason": "; ".join(d.reasons)}

    def second_verification(self, state: SliceState) -> SliceState:
        # Otro QE: sesión nueva y otro modelo, sin ver el primer informe.
        report, _, failure = self._evidence(
            state, "claude-fable-5-2", "qe_verifier_2", f"C10-{self.config.item}-second"
        )
        if report is None:
            return failure
        return {"next": "gate", "second_opinion": report.payload.recommendation}

    def remediate(self, state: SliceState) -> SliceState:
        report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        causes = frozenset(f.root_cause_phase for f in report.payload.findings)
        d = rules.remediation_step(
            attempt=state["attempt"],
            max_attempts=self.config.max_attempts,
            model_tier=state.get("model_tier", 0),
            has_design=self.config.has_design,
            root_causes=causes,
            repeated_finding=state.get("repeated_finding", False),
        )
        self._event("remediation", "orchestrator", d)
        behaviors = [f.behavior.model_dump() for f in report.payload.findings]
        match d.action:
            case "remediate":
                return {"next": "implement", "behaviors": behaviors}
            case "upgrade_model":
                return {
                    "next": "implement",
                    "behaviors": behaviors,
                    "attempt": 0,
                    "model_tier": state.get("model_tier", 0) + 1,
                    "repeated_finding": False,
                }
            case "back_to_spec":
                return {"next": "specify", "round": 0}
            case "fix_test":
                return {"next": "strategy", "fixing_tests": True}
            case _:  # activate_architect (no existe en la primera versión) o escalate
                return {"next": "escalate", "escalation_reason": f"{d.rule_id}: {d.action}"}

    def merge(self, state: SliceState) -> SliceState:
        freeze = self.registry.active_freeze(self.config.product)
        d = gitflow.merge_policy(
            f"feature/{self.config.item}",
            "dev",
            "orchestrator",
            gitflow.MergeContext(
                ci_green=True,
                gate_allows=True,
                target_frozen=freeze is not None,
                fixes_freeze=bool(freeze and freeze.get("fix_item") == self.config.item),
            ),
        )
        self._event("merge", "orchestrator", d, source=f"feature/{self.config.item}", target="dev")
        if d.outcome != "allow":
            return {"next": "escalate", "escalation_reason": "; ".join(d.reasons)}
        sha = self.workspace.merge(f"feature/{self.config.item}", "dev", item=self.config.item)
        self._event("merged", "orchestrator", sha=sha)
        return {"status": "merged", "next": "end"}

    def escalate(self, state: SliceState) -> SliceState:
        reason = state.get("escalation_reason") or "sin motivo registrado"
        esc = Escalation(
            envelope=self._envelope("C13", f"C13-{self.config.item}", "orchestrator", None, []),
            payload=EscalationPayload(
                reason=reason,
                question=f"El item {self.config.item} no puede avanzar automáticamente: {reason}",
                options=[
                    EscalationOption(id="A", action="Revisar y decidir el siguiente paso", risk="low"),
                    EscalationOption(id="B", action="Cancelar el item", risk="none"),
                ],
                recommendation="A",
                recommendation_source="exception_handler",
            ),
        )
        self.registry.publish(esc)
        self._event("escalated", "orchestrator", contract=esc.envelope.ref, reason=reason)
        return {"status": "escalated", "next": "end"}

    # ================================================================== grafo
    def build(self, checkpointer: Any = None) -> Any:
        g: Any = StateGraph(SliceState)
        nodes: dict[str, Callable[[SliceState], SliceState]] = {
            "specify": self.specify,
            "blind": self.blind,
            "compare": self.compare,
            "spec_gate": self.spec_gate,
            "strategy": self.strategy,
            "implement": self.implement,
            "verify": self.verify,
            "gate": self.gate,
            "second_verification": self.second_verification,
            "remediate": self.remediate,
            "merge": self.merge,
            "escalate": self.escalate,
        }
        for name, fn in nodes.items():
            g.add_node(name, fn)
        g.add_edge(START, "specify")

        spec_targets = {
            "blind": "blind",
            "compare": "compare",
            "gate": "spec_gate",
            "specify": "specify",
            "escalate": "escalate",
        }
        g.add_conditional_edges("specify", lambda s: s["next"], spec_targets)
        g.add_conditional_edges(
            "blind", lambda s: s["next"], {"compare": "compare", "blind": "blind", "escalate": "escalate"}
        )
        g.add_conditional_edges(
            "compare",
            lambda s: s["next"],
            {"gate": "spec_gate", "compare": "compare", "escalate": "escalate"},
        )
        g.add_conditional_edges(
            "spec_gate",
            lambda s: s["next"],
            {"strategy": "strategy", "specify": "specify", "escalate": "escalate"},
        )
        g.add_conditional_edges(
            "strategy",
            lambda s: s["next"],
            {"implement": "implement", "strategy": "strategy", "verify": "verify", "escalate": "escalate"},
        )
        g.add_conditional_edges(
            "implement",
            lambda s: s["next"],
            {"verify": "verify", "implement": "implement", "escalate": "escalate"},
        )
        g.add_conditional_edges(
            "verify", lambda s: s["next"], {"gate": "gate", "verify": "verify", "escalate": "escalate"}
        )
        g.add_conditional_edges(
            "gate",
            lambda s: s["next"],
            {
                "merge": "merge",
                "remediate": "remediate",
                "second_verification": "second_verification",
                "escalate": "escalate",
            },
        )
        g.add_conditional_edges(
            "second_verification",
            lambda s: s["next"],
            {"gate": "gate", "verify": "verify", "escalate": "escalate"},
        )
        g.add_conditional_edges(
            "remediate",
            lambda s: s["next"],
            {"implement": "implement", "specify": "specify", "strategy": "strategy", "escalate": "escalate"},
        )
        g.add_conditional_edges("merge", lambda s: s["next"], {"end": END, "escalate": "escalate"})
        g.add_edge("escalate", END)
        return g.compile(checkpointer=checkpointer)

    def run(self, *, recursion_limit: int = 80) -> SliceState:
        graph = self.build()
        final: SliceState = graph.invoke(
            {"item": self.config.item, "slice_id": self.config.slice_id, "status": "running"},
            {"recursion_limit": recursion_limit},
        )
        return final


def contract_json(c: Contract | BaseModel) -> str:
    return c.model_dump_json(indent=2)
