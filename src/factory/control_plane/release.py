"""Paso a producción (dev → main) al completar cada item. Sin personas salvo que se agote todo.

1. Condiciones previas (RELEASE-1..3): el item está en dev con la CI en verde y no hay línea parada.
2. PR `dev → main`: la CI del producto ejecuta las pruebas EXHAUSTIVAS (carga, estrés, picos,
   resistencia, regresión de rendimiento, ZAP activo, IDOR completo, humo de interfaz) y evalúa las
   gates de `main`, incluida la aceptación a ciegas del PO de cada item.
3. QE de release (otro agente, sin ver el código) lee el informe; si las gates están en verde y él
   no, decide un segundo QE con otro modelo (RELEASE-7).
4. Todo de acuerdo → merge en `main` con el commit verificado y etiqueta `release-<item>`.
   Algo en rojo → NO se sube: el cambio vuelve a pre como item de arreglo `<item>-fix`
   (si es rendimiento, además se congela dev y se avisa al Architect).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from factory.agents import outputs
from factory.agents.roles import ROLES
from factory.agents.runner import AgentCall, AgentError, AgentRunner
from factory.control_plane import rules
from factory.control_plane.registry import Registry
from factory.integrations.github import GitHubGateway, is_publication, pr_body
from factory.quality.delivery import report as delivery_report

Status = Literal["released", "failed", "blocked"]
PERF = ("stress_error_rate", "spike_p95_ms", "soak_degradation_ratio", "perf_regression_ratio",
        "load_p95_ms", "load_error_rate", "trinquete load_")  # fmt: skip


@dataclass(frozen=True)
class ReleaseResult:
    status: Status
    detail: str = ""
    failures: tuple[str, ...] = ()
    pr: str | None = None
    fix_item: str | None = None
    rule_id: str | None = None


@dataclass
class Releaser:
    registry: Registry
    github: GitHubGateway
    runner: AgentRunner
    product: str
    git: Callable[..., str]  # git en la copia gestionada del producto
    notify: Callable[[str], None] = lambda _: None
    timeout_s: int = 3 * 3600  # la prueba de resistencia dura al menos una hora
    poll_s: int = 60
    sleep: Callable[[float], None] = field(default=time.sleep)

    def _event(self, item: str, kind: str, d: rules.Decision | None = None, **data: Any) -> None:
        payload: dict[str, Any] = {"role": "orchestrator", "actor": "orchestrator", **data}
        if d:
            payload |= {"outcome": d.outcome, "action": d.action, "reasons": list(d.reasons)}
        self.registry.log_event(item, kind, payload, d.rule_id if d else None)

    # ------------------------------------------------------------------ pasos
    def _preconditions(self, item: str) -> rules.Decision:
        merged = any(e["kind"] == "merged" for e in self.registry.events(item))
        frozen = self.registry.active_freeze(self.product) is not None
        return rules.release_gate(
            slices_total=1,
            slices_in_dev=1 if merged else 0,
            ci_green_dev=merged,  # solo se mergea en dev con la CI en verde
            main_gates_passed=True,
            release_qe="PASS",
            open_incidents=1 if frozen else 0,
        )

    def _wait(self, pr: str) -> list[dict[str, str]]:
        waited = 0
        while True:
            checks = [c for c in self.github.checks(pr) if not is_publication(c)]
            if checks and all(c["bucket"] != "pending" for c in checks):
                return checks
            if waited >= self.timeout_s:
                return [{"name": "timeout", "bucket": "fail", "link": ""}]
            self.sleep(self.poll_s)
            waited += self.poll_s

    def _qe(self, item: str, facts: Mapping[str, Any], model: str | None) -> outputs.ReleaseVerdictOutput:
        role = ROLES["qe_release"]
        res = self.runner.run(
            AgentCall(
                role=role.name,
                model=model or role.model,
                effort=role.effort,
                prompt="# Informe de la release (solo hechos)\n"
                + json.dumps(facts, ensure_ascii=False, indent=2),
                output_model=role.output_model,
                system_prompt=role.system_prompt(),
                allowed_tools=(),
                disallowed_tools=role.disallowed_tools,
            )
        )
        self._event(item, "agent_call", role="qe_release", session=res.session_id, model=res.model)
        assert isinstance(res.output, outputs.ReleaseVerdictOutput)
        return res.output

    def _fail(
        self, item: str, pr: str | None, detail: str, failures: list[str], rule_id: str
    ) -> ReleaseResult:
        attempt = 1 + sum(1 for e in self.registry.events(item) if e["kind"] == "release_failed")
        fix = f"{item}-fix{attempt}"
        perf = [f for f in failures if f.startswith(PERF)]
        if perf:
            if self.registry.active_freeze(
                self.product
            ):  # la línea ya estaba parada: la reabre el nuevo arreglo
                self.registry.close_freeze(self.product, closed_by=f"{fix} (relevo)")
            self.registry.open_freeze(self.product, rule_id="RATCHET-1", reason="; ".join(perf), fix_item=fix)
            self._event(item, "stop_the_line", reason=perf, fix_item=fix)
            self._event(item, "architect_notified", reason=perf)
        self._event(item, "release_failed", pr=pr, failures=failures[:50], fix_item=fix)
        self.notify(f"No sube a producción: {detail}. Vuelve a pre como {fix}.")
        return ReleaseResult("failed", detail, tuple(failures), pr, fix, rule_id)

    # ------------------------------------------------------------------ release
    def release(self, item: str) -> ReleaseResult:
        pre = self._preconditions(item)
        if pre.outcome != "allow":
            self._event(item, "release_blocked", pre)
            return ReleaseResult("blocked", "; ".join(pre.reasons), rule_id=pre.rule_id)
        self.git("fetch", "--prune", "origin")
        head = self.git("rev-parse", "origin/dev")
        body = pr_body(f"Release {item}", "Paso de pre (dev) a pro (main).", self.registry.events(item))
        pr = self.github.find_pr("dev", "main") or self.github.open_pr("dev", "main", f"Release {item}", body)
        self._event(item, "release_started", pr=pr, sha=head)
        checks = self._wait(pr)
        failed = [c for c in checks if c["bucket"] not in ("pass", "skipping")]
        if failed:
            failures = self.github.failed_gates(failed) or [c["name"] for c in failed]
            d = rules.release_gate(slices_total=1, slices_in_dev=1, ci_green_dev=True,
                                   main_gates_passed=False, release_qe=None)  # fmt: skip
            self._event(item, "release_gate", d, failures=failures[:50])
            return self._fail(item, pr, "gates de producción en rojo", failures, d.rule_id)

        metrics = self.github.gate_metrics(checks)
        facts = {
            "gates_de_produccion": metrics,
            "entrega": delivery_report(
                item, self.registry.events(item), pipeline_metrics=metrics
            ).model_dump(),
        }
        try:
            first = self._qe(item, facts, None)
            d = rules.release_gate(slices_total=1, slices_in_dev=1, ci_green_dev=True,
                                   main_gates_passed=True, release_qe=first.recommendation)  # fmt: skip
            findings = list(first.findings)
            if d.action == "second_verification":
                self._event(item, "release_gate", d)
                second = self._qe(item, facts, "claude-fable-5-2")  # otro modelo, sin ver al primero
                findings += second.findings
                if second.recommendation == "PASS":
                    d = rules.Decision("allow", "release", "RELEASE-6", ("segundo QE a favor",))
                else:
                    d = rules.Decision("deny", "remediate", "RELEASE-7", ("los dos QE de release en contra",))
        except AgentError as exc:
            d = rules.Decision("escalate", "escalate", "RELEASE-8", (f"QE de release no disponible: {exc}",))
            findings = []
        self._event(item, "release_gate", d, findings=findings[:50])
        if d.outcome == "escalate":
            self.notify(f"La release necesita a una persona: {'; '.join(d.reasons)}")
            return ReleaseResult("blocked", "; ".join(d.reasons), pr=pr, rule_id=d.rule_id)
        if d.outcome != "allow":
            return self._fail(item, pr, "el QE de release no la aprueba", findings, d.rule_id)

        self.github.merge(pr, "dev", "main", head_sha=head, gate_allows=True)
        self.github.tag(f"release-{item}", self.github.branch_sha("main"))
        self._event(item, "released", pr=pr, sha=head)
        self.notify(f"En producción (main). PR: {pr}")
        return ReleaseResult("released", pr=pr, rule_id=d.rule_id)


@dataclass(frozen=True)
class Progress:
    """Dónde va un item en su camino a producción, leído del registro (para retomarlo tras una pausa)."""

    current: str  # el item o su arreglo en curso
    failures: tuple[str, ...] = ()
    releases_failed: int = 0
    current_merged: bool = False
    released: bool = False


def release_progress(registry: Registry, item: str) -> Progress:
    events = registry.events(item)
    if any(e["kind"] == "released" for e in events):
        return Progress(item, released=True)
    fails = [e for e in events if e["kind"] == "release_failed"]
    current = str(fails[-1]["data"].get("fix_item") or item) if fails else item
    failures = tuple(fails[-1]["data"].get("failures", [])) if fails else ()
    merged = any(e["kind"] == "merged" for e in registry.events(current))
    # RELEASE-8 (0.38.0): una versión nueva de la fábrica da un cupo nuevo de arreglos (como RESUME-1),
    # sin perder en qué arreglo iba.
    blocked = [i for i, e in enumerate(events) if e["kind"] == "build_escalated"]
    since = sum(
        1 for i, e in enumerate(events) if e["kind"] == "release_failed" and i > (blocked or [-1])[-1]
    )
    return Progress(current, failures, since, merged)


def _fix_sources(
    item: str, sources: dict[str, str], failures: tuple[str, ...], detail: str
) -> dict[str, str]:
    text = "\n".join(f"- {f}" for f in failures) or detail
    return {
        **sources,
        f"release://{item}": (
            f"La release de {item} no puede subir a producción. Fallos medidos por la CI y el QE "
            f"de release (deben quedar resueltos sin romper nada de lo anterior):\n{text}\n"
        ),
    }


def run_with_release(
    item: str,
    sources: dict[str, str],
    *,
    run_slice: Callable[[str, dict[str, str]], str],
    release: Callable[[str], ReleaseResult],
    max_fixes: int = 2,
    progress: Progress | None = None,
) -> tuple[str, list[ReleaseResult]]:
    """Item completo: pre (dev) y, si entra, pro (main). Si la release falla, la fábrica abre sola el
    item de arreglo con los fallos como fuente y lo vuelve a intentar; escala si se agotan los arreglos.
    Con `progress` retoma donde se quedó (sin repetir lo que ya está en dev ni abrir arreglos de más)."""
    p = progress or Progress(item)
    history: list[ReleaseResult] = []
    if p.released:
        return "released", history
    current, merged, failed = p.current, p.current_merged, p.releases_failed
    current_sources = sources if current == item else _fix_sources(item, sources, p.failures, "")
    while failed <= max_fixes:
        if not merged and run_slice(current, current_sources) != "merged":
            return "escalated", history
        merged = False
        result = release(item)
        history.append(result)
        if result.status == "released":
            return "released", history
        if result.status == "blocked" or result.fix_item is None:
            return "escalated", history
        failed += 1
        current = result.fix_item
        current_sources = _fix_sources(item, sources, result.failures, result.detail)
    return "escalated", history
