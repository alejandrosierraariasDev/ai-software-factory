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

import contextlib
import dataclasses
import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from factory.agents import outputs
from factory.agents.roles import ROLES
from factory.agents.runner import AgentCall, AgentError, AgentResult, AgentRunner
from factory.contracts.base import Contract, Envelope, Producer
from factory.contracts.models import (
    Behavior,
    BlindDerivation,
    Escalation,
    EscalationOption,
    EscalationPayload,
    ImplementationSubmission,
    ImplementationSubmissionPayload,
    QualityEvidenceReport,
    QualityEvidenceReportPayload,
    QualityStrategy,
    QualityStrategyPayload,
    RequirementsSpecification,
    ReviewReport,
    ReviewReportPayload,
)
from factory.control_plane import exception_handler, gitflow, rules
from factory.control_plane.board import CHECKS_PCT, tests_pct
from factory.control_plane.firewall import evaluator_view
from factory.control_plane.publisher import DeliveryOutcome, LocalPublisher, Publisher
from factory.control_plane.registry import Registry
from factory.control_plane.verifiers import verify_evidence, verify_spec, verify_strategy, verify_submission
from factory.control_plane.verifiers.common import VerificationResult, Violation
from factory.control_plane.verifiers.evidence import derive_requirement_results
from factory.control_plane.verifiers.locators import fragile_locators
from factory.control_plane.verifiers.spec import priority_quotes_ok, resolve_criteria
from factory.integrations.jira import is_design_guide
from factory.quality import domains, visual
from factory.quality.container_harness import APP_ENV_FILE, FAILURES_DIR, read_dependencies
from factory.quality.gate_figures import PROTECTED, judge_of, runs_of, zone_of
from factory.quality.gates import raise_plan_to_floor
from factory.quality.harness import restore_functions, tc_key, test_functions, undefined_names
from factory.quality.metrics import factory_metrics
from factory.quality.presets import write_revisions, written_revisions
from factory.quality.ratchet import updated_baseline
from factory.quality.standards import add_lesson, developer_lessons, developer_standards, scratch_paths
from factory.version import methodology_version
from factory.workspace import GitWorkspace

if TYPE_CHECKING:
    from factory.quality.presets import Stack

Status = Literal["running", "merged", "escalated"]


# SHOTS-1 (0.107.0): en FACT-43 el PO rechazó dos veces porque «el IPC pasa de 100 a 266,7 en dos años»: eran
# los datos inventados del doble del QE, con los que se hacen las capturas, no la web publicada.
SIMULATED_DATA = (
    "Las capturas se hacen con la app conectada a los datos SIMULADOS de las pruebas del QE, no al INE ni a "
    "la web publicada: las cifras, los periodos y los titulares que salen de ellas son inventados a "
    "propósito. "
    "No rechaces porque las cifras no sean creíbles ni por cuántos periodos salen; juzga el aspecto y que la "
    "app se comporte como dice la spec con esos datos."
)

PRODUCTS_DIR = Path(__file__).resolve().parents[3] / "productos"  # datos de cada producto en la fábrica

DISCARDED_NOTE = (
    "# La última entrega se DESHIZO porque empeoraba (más requisitos en rojo que la mejor)\n"
    "El código de la rama es la mejor entrega hasta ahora, no la descartada: que sus cambios no estén "
    "es lo esperado. No la repitas; parte de la mejor y busca otro enfoque para lo que aún falla."
)


class SliceState(TypedDict, total=False):
    item: str
    slice_id: str
    status: Status
    round: int
    spec_ok: bool
    spec_violations: list[list[str]]
    fixing_tests: bool
    test_findings: list[dict[str, Any]]  # FIX-12 (0.82.0): lo que el verificador vio en las pruebas del QE
    qe_blamed: str  # HELP-4 (0.79.0): el Arquitecto dice que el fallo está en las pruebas del QE
    skipped_tests: list[
        dict[str, Any]
    ]  # SKIP-1 (0.71.0): pruebas del QE que se omiten y dejan requisitos sin verificar
    app_tests_needed: list[str]  # ACCEPT-5 (0.57.0): criterios sin prueba contra la app desplegada
    app_tests_requests: int
    test_fixes: int  # FIX-11 (0.60.0)
    qe_fix_version: str  # QUOTA-2 (0.115.0): versión de la fábrica con la que se gastó el cupo del QE
    marks_before: list[str]  # NEWMARK-1 (0.117.0): marcas de la estrategia verificada, al corregir
    quality_only: bool  # LIGHT-3 (0.108.0): el arreglo es solo de estilo, cobertura o mutación
    sync_attempts: int  # SYNC-1 (0.63.0)
    sync_dev: str  # SYNC-2 (0.155.0): dev con el que se resolvió el último choque
    dev_moved: int  # PAR-3 (0.98.0)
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
    claimed: list[str]  # CLAIM-3 (0.160.0): rutas declaradas en entregas rechazadas de este tramo
    flow: int  # versión del orden de pasos con la que empezó (FLOW)
    invalid_outputs: int
    infra_failures: int
    escalation_reason: str
    allowed_paths: list[str]
    stacks: list[str]
    harness_refreshed: bool
    architect_takeover: bool  # 0.47.0: el Arquitecto programa en lugar del Developer
    architect_attempts: int
    architect_lesson: str  # 0.48.0 (ARCH-2): se apunta en el producto solo si la entrega se fusiona
    contracts_hash: str  # 0.46.1: contratos grabados con que el QE hizo sus pruebas
    discarded: dict[str, Any] | None  # 0.45.2: entrega deshecha por empeorar (FIX-9), para no repetirla
    refresh_tools: list[str]  # 0.45.0: herramientas cuyos scripts rehace el QE (definición más nueva)
    stack_attempts: int
    stack_problems: list[str]
    strategy_problems: list[str]
    rehearsed: bool  # REHEARSE-1 (0.130.0): la corrección del QE ya se ensayó contra la app en esta vuelta
    submission_problems: list[str]
    previous_ci: list[str]
    ci_attempt: int  # vueltas de CI en rojo (cupo propio, 0.27.0)
    progress_rounds: int  # PROGRESS-1 (0.173.0): vueltas de más porque el fallo era otro
    previous_failed: int  # requisitos en rojo en la verificación anterior (0.30.0)
    extra_rounds: int  # vueltas extra por progreso (FIX-8, 0.30.0)
    best: dict[str, Any]  # mejor entrega verificada: failed, sha, behaviors (FIX-9, 0.31.0)
    acceptance_missed: list[str]  # criterios que el PO no revisó (ACCEPT-4, 0.34.0)
    resume_at: str | None  # bloqueada en desarrollo: la próxima versión sigue desde ahí (RESUME-1, 0.32.0)
    po_accepted: bool
    app_ratio: float
    previous_rejections: list[str]
    architect_escalation: str  # lo último que el Architect pasó al orquestador (HELP-2, 0.36.0)


MAX_DEV_MOVED = 3  # PAR-3: veces que se trae dev y se entrega otra vez porque otra parte entró antes
MAX_SYNC_ATTEMPTS = 2  # SYNC-1: veces que el Arquitecto resuelve conflictos con dev en un item
NOT_COLLECTED = "no llegó a ejecutarse: el ejecutor de pruebas no la recogió"
# REPEAT-1 (0.132.0, idea de gdd): a la tercera vez que falla lo mismo, relevo corto y un modelo más
REPEAT_AFTER = 3
RELAY_ROUNDS = 4
RELAY_ROLES = frozenset({"developer", "architect_fix", "qe_strategy"})
MODEL_UP = {"claude-sonnet-5-5": "claude-opus-5-5"}  # RUN-1 (0.101.0)
SUITE_NOT_RUN = "los tests no llegaron a ejecutarse"  # lo escribe el arnés de caja negra (SUITE-1)
DIAGNOSES = Path(__file__).parent / "diagnoses"  # DIAG-1 (0.171.0): un fichero por parte
DIAGNOSED = "DIAG-1: "
MAX_PROGRESS_ROUNDS = 4  # PROGRESS-1 (0.173.0): vueltas de más por parte y reanudación si el fallo es otro


def plain_test_paths(out: outputs.StrategyOutput) -> outputs.StrategyOutput:
    """PATH-2 (0.176.0): la ruta de una prueba es relativa a su suite. En FACT-80, al enseñarle al QE sus
    pruebas como `blackbox/tests/…` (PATCH-1), copió esa forma en los casos de la estrategia: la fábrica no
    encontró el fichero entre las pruebas sobre la app, contó «0 de 5 criterios comprobados en la app», el QE
    recibió cinco encargos de añadir pruebas que ya existían y la CI rechazó la entrega. Se quita el nombre
    de la suite cuando va delante, en los ficheros y en los casos."""
    files = [f.model_copy(update={"path": f.path.removeprefix("./").removeprefix(f.suite + "/")})
             for f in out.test_files]  # fmt: skip
    known = {f.path for f in files}

    def plain(path: str) -> str:
        for suite in ("blackbox", "native"):
            rest = path.removeprefix("./").removeprefix(suite + "/")
            if rest != path and rest in known and path not in known:
                return rest
        return path

    cases = [tc.model_copy(update={"path": plain(tc.path)}) for tc in out.strategy.test_cases]
    return out.model_copy(
        update={"test_files": files, "strategy": out.strategy.model_copy(update={"test_cases": cases})}
    )


UNCHANGED = "="  # PATCH-1 (0.174.0): contenido de un fichero de prueba que el QE devuelve sin cambios
OWN_TESTS_LIMIT = 150_000  # PATCH-1 (0.174.0): caracteres de sus pruebas que el QE recibe al corregir
MAX_TEST_FIXES = 2  # FIX-11: veces que el QE rehace sus pruebas; LIGHT-2 (0.108.0): por parte
# LIGHT-1 (0.108.0): FACT-43 gastó 16 $ en 10 correcciones del QE con Opus
NEW_MARK = "LOCATE-1 la marca"
VALID_MARK = re.compile(r"^[a-z0-9][a-z0-9-]*$")  # el mismo patrón que TestHook.test_id
MAX_STRATEGY_ATTEMPTS = 3
PRIOR_CHARS = 20000  # PRIOR-1: pruebas de partes anteriores que ve el QE al corregir
QE_FIX_MODEL = rules.MODEL_LADDER[0]
# LIGHT-3 (0.108.0): gates que no miden lo que hace la app
QUALITY_ONLY = (
    "lint_errors", "max_cyclomatic_complexity", "max_cognitive_complexity", "duplication_ratio", "coverage",
    "mutation",
)  # fmt: skip
APP_TESTS_REQUESTS = 2  # ACCEPT-5: veces que el QE puede añadir pruebas en la app por un rechazo del PO


@dataclass
class SliceConfig:
    item: str
    slice_id: str = "SL-1"
    product: str = "product"
    allowed_paths: tuple[str, ...] = ("src/*", "tests/*")
    max_rounds: int = 2  # el QE revisa una vez y el PO corrige una vez (SPEC-10)
    max_attempts: int = 2  # intentos del Developer antes del Arquitecto (0.56.0: eran 3)
    architect_attempts: int = 1  # 0.47.0 (ARCH-1): después, intentos del Arquitecto; COST-1 (0.95.0): era 2
    has_design: bool = False
    needs_stack: bool = False  # primer item del producto: el Architect fija el stack y el QE el harness
    preflight: bool = False  # PRE-1 (0.56.0): F1–F2 y sus gates antes de abrir la PR (en la nube, sí)
    # INCR-1 (0.162.0): dónde guarda la prueba previa los resultados de la mutación del producto
    mutation_cache: Path | None = None
    mutation_seed: Callable[[], object] | None = None  # INCR-2 (0.164.0): lo trae de la CI si falta
    green_fast: bool = False  # GREEN-1 (0.173.0): con todo en verde, veredicto sin agente
    gdd: bool = False  # 0.131.0: medidas tomadas de gdd (Gate-Driven Development); se activan por producto
    protected: tuple[str, ...] = ()  # ZONE-1 (0.135.0): zona protegida que declara la persona
    domain: str | None = None  # DOMAIN-1 (0.136.0): dominio de negocio del producto (pruebas obligatorias)


@dataclass
class Factory:
    runner: AgentRunner
    registry: Registry
    workspace: GitWorkspace
    config: SliceConfig
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    publisher: Publisher | None = None  # por defecto, en local (demo y tests)
    on_stack: Callable[[list[str], list[str]], None] | None = None  # guarda stack y rutas del producto
    notify: Callable[[str], None] | None = None  # avisos del orquestador: al registro de conversaciones
    on_role: Callable[[str], None] | None = None  # el tablero de Jira: qué agente tiene la historia
    on_progress: Callable[[int, str], None] | None = None  # (completitud %, nota) para el tablero (0.36.0)
    conversation: Callable[[str, str, str, Any, str | None], None] | None = None  # (rol, modelo, mensaje,
    # respuesta, error): lo que se dicen agente y orquestador, fuera de Jira
    # PRE-2 (0.92.0): la prueba previa arranca con cada entrega del Developer, a la vez que el QE verifica
    preflight_run: Callable[..., tuple[str, ...] | None] | None = None  # por defecto, preflight.run
    early: dict[str, Any] = field(default_factory=dict, repr=False)  # sha → Future con su resultado
    green_sha: str = ""  # la última entrega cuya prueba previa salió en verde
    cut_sha: str = ""  # PART-1 (0.145.0): la última entrega cuya prueba previa se cortó sin hallar nada

    @property
    def pub(self) -> Publisher:
        if self.publisher is None:
            self.publisher = LocalPublisher(self.workspace)
        return self.publisher

    def _allowed(self, state: SliceState) -> tuple[str, ...]:
        return tuple(state.get("allowed_paths") or self.config.allowed_paths)

    def _architect_left(self, state: SliceState) -> bool:
        return state.get("architect_attempts", 0) < self.config.architect_attempts

    def _contracts_hash(self) -> str:
        """Huella de los contratos grabados del producto (para saber si el QE ya los usó)."""
        import hashlib

        source = PRODUCTS_DIR / self.config.product / "dependencies"
        files = sorted(source.glob("*.json")) if self.config.product and source.is_dir() else []
        if not files:
            return ""  # sin contratos: nada que rehacer
        return hashlib.sha256(b"".join(f.name.encode() + f.read_bytes() for f in files)).hexdigest()[:16]

    def _tests_hash(self) -> str:
        """0.58.0 (FIX-10): huella de las pruebas ocultas del QE. Dos recuentos de fallos solo se comparan si
        se midieron con las mismas pruebas."""
        import hashlib

        root = self.workspace.hidden_dir
        files = sorted(p for p in root.rglob("*") if p.is_file()) if root.is_dir() else []
        digest = hashlib.sha256()
        for f in files:
            digest.update(str(f.relative_to(root)).encode() + f.read_bytes())
        return digest.hexdigest()[:16]

    def _sync_contracts(self) -> bool:
        """0.46.0: copia a la rama los contratos reales grabados del producto que guarda la fábrica
        (productos/<producto>/dependencies/*.json → qa/dependencies/). El producto solo acepta cambios por
        la fábrica, así que entran con la historia, como cualquier otro commit del orquestador."""
        source = PRODUCTS_DIR / self.config.product / "dependencies"
        if not self.config.product or not source.is_dir():
            return False
        target = self.workspace.repo / "qa" / "dependencies"
        changed = False
        for f in sorted(source.glob("*.json")):
            dest = target / f.name
            if not dest.is_file() or dest.read_bytes() != f.read_bytes():
                target.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(f.read_bytes())
                changed = True
        if changed:
            self.workspace.commit_all(role="orchestrator", item=self.config.item, message=(
                f"{self.config.item}: contrato real grabado de las dependencias"), session_id="orchestrator",
                model=None)  # fmt: skip
        return changed

    def _start_branch(self) -> str:
        """Crea feature/<item> y le pone la referencia vigente de los trinquetes (mejor medida aceptada)."""
        head = self.pub.prepare(self.config.item)
        self._sync_contracts()
        head = self.workspace.head()
        baseline = self.registry.baseline(self.config.product)
        target = self.workspace.repo / "qa" / "baseline.json"
        content = json.dumps(baseline, indent=2, sort_keys=True) + "\n"
        if baseline and (not target.is_file() or target.read_text() != content):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
            head = self.workspace.commit_all(
                role="orchestrator",
                item=self.config.item,
                message=f"{self.config.item}: referencia de los trinquetes",
                session_id="orchestrator",
                model=None,
            )
        return head

    def _app_facts(self) -> dict[str, Any]:
        """Lo que el QE necesita saber del producto para escribir tests válidos con cualquier stack."""
        from factory.quality.container_harness import (
            APP_ALIAS,
            APP_HEALTH,
            APP_PORT,
            APP_SERVICE,
            CONTRACT_RULE,
            DOUBLES_CONTRACT,
            native_dir,
            read_contracts,
            read_dependencies,
            read_stacks,
        )

        stacks = read_stacks(self.workspace.repo)
        return {
            "stacks": stacks or "aún sin fijar",
            "contrato_de_la_app": {
                "arranque": "docker compose up",
                "servicio": APP_SERVICE,
                "url_en_tus_tests": f"variable APP_URL (http://{APP_ALIAS}:{APP_PORT})",
                "salud": APP_HEALTH,
            },
            "carpeta_de_tests_nativos": {s: native_dir(s) for s in stacks if native_dir(s)}
            or "solo caja negra",
            "dependencias_externas": read_dependencies(self.workspace.repo) or "ninguna declarada",
            "dobles_de_prueba": DOUBLES_CONTRACT,
            **(
                {"contratos_reales_grabados": {"regla": CONTRACT_RULE, **contracts}}
                if (contracts := read_contracts(self.workspace.repo))
                else {}
            ),
        }

    def _notify(self, text: str) -> None:
        if self.notify:
            try:
                self.notify(text)
            except Exception as exc:  # noqa: BLE001 - un aviso fallido no para la fábrica
                self._event("notify_failed", "orchestrator", error=str(exc)[:300])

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
        if decision and self.notify and kind not in ("agent_call", "contract"):
            reasons = "; ".join(decision.reasons[:5])
            self._notify(f"{kind} {decision.rule_id}: {decision.outcome}/{decision.action}"
                         + (f" — {reasons}" if reasons else ""))  # fmt: skip

    def _call(
        self,
        role_name: str,
        prompt: str,
        *,
        model: str | None = None,
        cwd: bool = False,
        write_paths: tuple[str, ...] = (),
        at: Path | None = None,
    ) -> AgentResult:
        role = ROLES[role_name]
        if self.config.gdd and role_name in RELAY_ROLES and (relay := self._relay()):
            prompt += relay  # REPEAT-1 (0.132.0, idea de gdd)
            model = MODEL_UP.get(model or role.model, model or role.model)
        call = AgentCall(
            role=role.name,
            model=model or role.model,
            effort=role.effort,
            prompt=prompt,
            output_model=role.output_model,
            system_prompt=role.system_prompt(),
            allowed_tools=role.allowed_tools,
            disallowed_tools=role.disallowed_tools,
            cwd=self.workspace.repo if cwd else at,
            write_allowed_paths=write_paths,
            timeout_s=role.timeout_s,
        )
        if self.on_role:
            try:
                self.on_role(role.name)
            except Exception as exc:  # noqa: BLE001 - el tablero no para la fábrica
                self._event("board_failed", "orchestrator", error=str(exc)[:300])
        try:
            result = self.runner.run(call)
        except AgentError as exc:
            self._converse(role.name, call.model, prompt, None, str(exc))
            raise
        self._event("agent_call", role.name, session=call.session_id, model=call.model, usage=result.usage)
        self._converse(role.name, result.model or call.model, prompt, result.output, None)
        return result

    def _domain_done(self) -> set[str]:
        """DOMAIN-1 (0.137.0, decisión de la persona): las pruebas del dominio se exigen una vez por producto.
        Cuentan las que cubrió una parte ya integrada de este producto."""
        if not self.config.domain:
            return set()
        return {
            c
            for e in self.registry.events_of_kind("domain_covered")
            if e["data"].get("product") == self.config.product
            and e["data"].get("domain") == self.config.domain
            for c in e["data"].get("covers", [])
        }

    def _zones(self, state: SliceState, head: str) -> set[str]:
        """ZONE-1 (0.135.0): zonas que toca la rama desde su punto de partida (vacío si gdd está apagado)."""
        base = state.get("base_sha")
        if not self.config.gdd or not base:
            return set()
        return {zone_of(f, self.config.protected) for f in self.workspace.changed_files(base, head)}

    def _relay(self) -> str:
        """REPEAT-1 (0.132.0, idea de gdd): a la tercera vez que falla la misma comprobación, el siguiente
        intento no sigue a ciegas. Lleva un relevo corto (qué falla otra vez y qué se intentó) y sube un nivel
        de modelo. Cada llamada ya empieza con contexto limpio; el relevo es lo único que se arrastra."""
        events = self.registry.events(self.config.item)
        fails = Counter(r["gate"] for r in runs_of(events) if r.get("result") == "fail")
        repeated = sorted(g for g, n in fails.items() if n >= REPEAT_AFTER)
        if not repeated:
            return ""
        self._event("obstacle_repeated", "orchestrator", rule="REPEAT-1", gates=repeated)

        def why(d: dict[str, Any]) -> str:
            return " ".join(str(d.get("reason") or d.get("detail") or d.get("reasons") or "").split())[:240]

        tried = [f"- {e['kind']} {e.get('rule_id') or ''}: {why(e['data'])}" for e in events
                 if e["kind"] in ("remediation", "ci_failed", "escalated")][-RELAY_ROUNDS:]  # fmt: skip
        return (
            "\n\n# Relevo: obstáculo repetido (REPEAT-1)\n"
            f"Estas comprobaciones han fallado {REPEAT_AFTER} veces o más: {', '.join(repeated)}. "
            "No repitas lo que ya se intentó: busca la causa de fondo y cambia de enfoque.\n"
            "Lo último que se intentó:\n" + "\n".join(tried)
        )

    def _progress(self, pct: int, note: str) -> None:
        if self.on_progress:
            try:
                self.on_progress(pct, note)
            except Exception as exc:  # noqa: BLE001 - el tablero no para la fábrica
                self._event("board_failed", "orchestrator", error=str(exc)[:300])

    def _converse(self, role: str, model: str, prompt: str, output: Any, error: str | None) -> None:
        if self.conversation:
            try:
                self.conversation(role, model, prompt, output, error)
            except Exception as exc:  # noqa: BLE001 - el registro no para la fábrica
                self._event("conversation_failed", "orchestrator", error=str(exc)[:300])

    @staticmethod
    def _dump(data: Any) -> str:
        return json.dumps(data, ensure_ascii=False, indent=2, default=str)

    def _spec(self) -> RequirementsSpecification:
        return self.registry.get_typed(RequirementsSpecification, f"C04-{self.config.item}")

    def _last_valid_spec(self) -> RequirementsSpecification | None:
        """La versión más reciente de la spec de este item que pasa la verificación, si hay alguna."""
        cid = f"C04-{self.config.item}"
        for version in range(self.registry.next_version(cid) - 1, 0, -1):
            try:
                spec = self.registry.get_typed(RequirementsSpecification, cid, version)
            except Exception:  # noqa: BLE001 - versión ausente o de otro formato: se salta
                continue
            if spec.payload.requirements and verify_spec(spec, self.workspace.sources()).ok:
                return spec
        return None

    def _strategy(self) -> QualityStrategy:
        return self.registry.get_typed(QualityStrategy, f"C08-{self.config.item}")

    def _strategy_or_none(self) -> QualityStrategy | None:
        try:
            return self._strategy()
        except Exception:  # noqa: BLE001 - sin estrategia guardada no hay nada que apuntar
            return None

    def _agent_failure(self, state: SliceState, exc: AgentError, retry_to: str) -> SliceState:
        # COUNT-1 (0.76.0): cada tipo de fallo lleva su contador. En FACT-24 un corte por tiempo (infra) y una
        # primera salida sin formato sumaron 2 en el mismo contador y la parte se bloqueó por «salida no
        # válida repetida» (EX-09) sin haberse repetido.
        key: Literal["infra_failures", "invalid_outputs"] = (
            "infra_failures" if exc.kind == "infra" else "invalid_outputs"
        )
        n = state.get(key, 0) + 1
        facts = (
            {"infra_error": True, "infra_retries": n - 1, "timed_out": getattr(exc, "timed_out", False)}
            if exc.kind == "infra"
            else {"agent_output_invalid": n}
        )
        d = exception_handler.handle(facts)
        self._event(
            "exception", "orchestrator", rules.Decision("deny", d.action, d.row_id, (str(exc)[:1000],))
        )
        if d.action in ("retry_new_session", "retry_backoff"):
            return {key: n, "next": retry_to}  # type: ignore[misc]
        why = f"{d.row_id}: {exc}"
        out: SliceState = {key: n, "next": "escalate", "escalation_reason": why}  # type: ignore[misc]
        if state.get("best") and retry_to in ("implement", "verify"):
            # RESUME-2 (0.50.0): un fallo ajeno en desarrollo no tira lo hecho (se retoma la mejor entrega)
            out = {**out, "resume_at": "implement"}
        return out

    # ================================================================== arranque del producto
    def _harness_refresh(self, state: SliceState) -> SliceState:
        """0.45.0: si la definición de alguna herramienta es más nueva que la que usó el QE al escribir los
        scripts del producto, el QE rehace solo esa parte antes de seguir (p. ej. la resistencia por
        tendencia y memoria). Una vez por item."""
        from factory.quality.presets import outdated

        stack_file = self.workspace.repo / "qa" / "stack.json"
        if state.get("harness_refreshed") or not stack_file.is_file():
            return {"next": "strategy"}
        stacks = json.loads(stack_file.read_text(encoding="utf-8")).get("stacks", [])
        stale = outdated(stacks, written_revisions(self.workspace.repo, stacks))
        if not stale:
            return {"next": "strategy"}
        return {
            "next": "harness",
            "base_sha": state.get("base_sha") or self._start_branch(),
            "stacks": stacks,
            "allowed_paths": list(self._allowed(state)),
            "refresh_tools": [t.name for t in stale],
        }

    def bootstrap(self, state: SliceState) -> SliceState:
        """Primer item: el Architect fija el stack, el QE y el Architect el plan de gates y el QE el harness.
        Todo se comprueba con código antes de aceptarlo; nada de esto lo decide una persona."""
        if not self.config.needs_stack or state.get("stacks"):
            return self._harness_refresh(state)
        from factory.control_plane.gate_planning import plan_gates
        from factory.product_template import refresh_managed_files
        from factory.products import developer_paths_ok
        from factory.quality.gates import export_plan, floor_plan
        from factory.quality.presets import PRESETS, missing_test_types, validate_stacks

        n = state.get("stack_attempts", 0) + 1
        base = state.get("base_sha") or self._start_branch()
        catalog = {k: sorted({t.name for t in v}) for k, v in PRESETS.items()}
        prompt = (
            f"# Fuentes autorizadas del producto\n{self._dump(self.workspace.sources())}\n\n"
            f"# Especificación revisada de esta historia\n{contract_json(self._spec().payload)}\n\n"
            f"# Stacks disponibles y sus herramientas de calidad\n{self._dump(catalog)}\n\n"
            f"# Publicación (regla fija de la fábrica)\n{PUBLISH_RULE}"
        )
        if state.get("stack_problems"):  # el reintento lleva los motivos del rechazo
            prompt += "\n\n# Tu propuesta anterior no cumple estas reglas; corrígela\n" + "\n".join(
                f"- {p}" for p in state["stack_problems"]
            )
        try:
            res = self._call("architect_stack", prompt, cwd=True)
        except AgentError as exc:
            return {"stack_attempts": n, "base_sha": base, **self._agent_failure(state, exc, "bootstrap")}
        assert isinstance(res.output, outputs.StackDecisionOutput)
        stacks = res.output.stacks
        packaging = [
            "Dockerfile",
            "compose.yaml",
            ".dockerignore",
        ]  # contrato de la app: siempre del Developer
        paths = [*res.output.developer_paths, *(p for p in packaging if p not in res.output.developer_paths)]
        problems = [f"stack desconocido: {x}" for x in stacks if x not in PRESETS]
        if not problems:
            problems += validate_stacks(stacks)  # type: ignore[arg-type]
            gaps = missing_test_types(stacks, self.config.domain)  # type: ignore[arg-type]
            problems += [f"{k}: faltan {v}" for k, v in gaps.items()]
        problems += [f"ruta prohibida para el Developer: {p}" for p in developer_paths_ok(paths)]
        if not res.output.publish_build.strip() or not res.output.publish_dir.strip():
            problems.append(
                "falta cómo se construye la web estática para GitHub Pages (publish_build y publish_dir)"
            )
        elif res.output.publish_dir.strip().strip("/") in ("", ".", "qa", ".github"):
            problems.append(f"publish_dir no válido: {res.output.publish_dir}")
        d = rules.Decision("allow", "apply", "STACK-1") if not problems else rules.Decision(
            "deny" if n < 2 else "escalate", "retry" if n < 2 else "escalate", "STACK-2", tuple(problems)
        )  # fmt: skip
        self._event("stack_decision", "architect", d, stacks=stacks, developer_paths=paths)
        if problems:
            nxt = "bootstrap" if n < 2 else "escalate"
            return {"stack_attempts": n, "base_sha": base, "next": nxt, "stack_problems": problems,
                    "escalation_reason": "Stack del Architect inválido: " + "; ".join(problems)}  # fmt: skip

        repo = self.workspace.repo
        (repo / "qa").mkdir(exist_ok=True)
        (repo / "qa" / "stack.json").write_text(json.dumps({"stacks": stacks}, indent=2) + "\n")
        deps = {
            k: v
            for k, v in res.output.dependencies.items()
            if DEPENDENCY_NAME.fullmatch(k) and ENV_NAME.fullmatch(v)
        }
        (repo / "qa" / "dependencies.json").write_text(json.dumps(deps, indent=2, sort_keys=True) + "\n")
        publish = {
            "build": res.output.publish_build.strip(),
            "dir": res.output.publish_dir.strip().strip("/"),
        }
        (repo / "qa" / "publish.json").write_text(json.dumps(publish, indent=2) + "\n")
        self.workspace.commit_all(role="architect", item=self.config.item, message=(
            f"{self.config.item}: stack del producto ({', '.join(stacks)})"), session_id=res.session_id,
            model=res.model)  # fmt: skip

        outcome, gd = plan_gates(
            self.runner,
            floor_plan(self.config.product, stacks, api=False),  # solo GitHub Pages: web estática, sin API
            stacks=stacks,  # type: ignore[arg-type]
            spec_facts={"fuentes": sorted(self.workspace.sources())},
            design_facts={"stacks": stacks, "developer_paths": paths},
            log=lambda kind, role, dec, data: self._event(kind, role, dec, **data),
        )
        if gd.outcome != "allow":
            return {"next": "escalate", "base_sha": base, "escalation_reason": "; ".join(gd.reasons)}
        (repo / "qa" / "gates.json").write_text(
            json.dumps(export_plan(outcome.plan), ensure_ascii=False, indent=2) + "\n"
        )
        refresh_managed_files(repo, self.config.product)
        before = self.workspace.commit_all(role="orchestrator", item=self.config.item, message=(
            f"{self.config.item}: plan de gates (suelo + QE + Architect)"), session_id="orchestrator",
            model=None)  # fmt: skip
        return {"next": "harness", "base_sha": before, "stacks": stacks, "allowed_paths": paths}

    def harness(self, state: SliceState) -> SliceState:
        """El QE escribe los scripts de cada fase. Paso aparte para reintentarlo sin repetir el stack."""
        from factory.quality.presets import PHASES, phases_for, tools_for

        repo = self.workspace.repo
        stacks, paths, before = state["stacks"], state["allowed_paths"], state["base_sha"]
        self.workspace.discard_changes()  # lo que dejara a medias un intento cortado no cuenta
        typed = cast("list[Stack]", stacks)
        tools = {
            stage: {
                ph: [t.model_dump() for t in ts]
                for ph, ts in phases_for(typed, stage, self.config.domain).items()
                if ts
            }  # fmt: skip
            for stage in ("dev", "main")
        }
        refresh = list(state.get("refresh_tools") or [])
        if refresh:  # 0.45.0: solo las herramientas con definición nueva
            changed_tools = [t for t in tools_for(typed) if t.name in refresh]
            phases = sorted({t.phase for t in changed_tools})
            expected = [f"qa/phases/{st}/{ph}.sh" for st in stacks for ph in phases]
            task = (
                f"# Stacks\n{self._dump(stacks)}\n\n# Actualización del harness (no lo escribas de cero)\n"
                "Los scripts de qa/phases/ ya existen y funcionan. Cambia SOLO lo necesario para que estas "
                "herramientas cumplan su definición nueva (métricas, método y umbrales), sin tocar el resto "
                f"de pasos:\n{self._dump([t.model_dump() for t in changed_tools])}\n\n"
                f"# Scripts afectados\n{self._dump(expected)}"
            )
        else:
            expected = [f"qa/phases/{st}/{ph}.sh" for st in stacks for ph in PHASES]
            task = (
                f"# Stacks\n{self._dump(stacks)}\n\n# Scripts que debes escribir\n{self._dump(expected)}\n\n"
                f"# Herramientas por paso y fase (preset aprobado)\n{self._dump(tools)}"
            )
        try:
            hres = self._call("qe_harness", task, cwd=True, write_paths=("qa/phases/*",))
        except AgentError as exc:
            return self._agent_failure(state, exc, "harness")
        assert isinstance(hres.output, outputs.HarnessOutput)
        stray = self.workspace.discard_outside("qa/phases/")  # borradores y cachés del agente
        if stray:
            self._event("harness_cleanup", "orchestrator", removed=stray[:50], total=len(stray))
        write_revisions(repo, stacks)  # qué versión de cada herramienta queda escrita (0.45.0)
        after = self.workspace.commit_all(role="qe_harness", item=self.config.item, message=(
            f"{self.config.item}: harness de calidad (fases del preset)"), session_id=hres.session_id,
            model=hres.model)  # fmt: skip
        changed = set(self.workspace.changed_files(before, after))
        claimed = {fc.path for fc in hres.output.files_changed}
        issues = [f"fuera de qa/phases: {p}" for p in sorted(changed) if not p.startswith("qa/phases/")]
        issues += [f"falta {p}" for p in expected if not (repo / p).is_file()]
        # Manda git: si la lista que declara el agente no coincide, se avisa pero no se para la historia.
        mismatch = (f"declaró {sorted(claimed ^ changed)} distinto de git",) if claimed != changed else ()
        hd = rules.Decision("allow", "apply", "HARNESS-1", mismatch) if not issues else rules.Decision(
            "escalate", "escalate", "HARNESS-2", tuple(issues))  # fmt: skip
        self._event("harness", "qe_harness", hd, sha=after)
        if issues:
            return {
                "next": "escalate",
                "base_sha": after,
                "escalation_reason": "Harness del QE: " + "; ".join(issues),
            }
        if refresh:
            # el plan sube al suelo vigente (solo se añaden gates: nunca baja), ahora que hay quien las mida
            if raise_plan_to_floor(repo / "qa" / "gates.json"):
                after = self.workspace.commit_all(role="orchestrator", item=self.config.item, message=(
                    f"{self.config.item}: plan de gates al suelo vigente"), session_id="orchestrator",
                    model=None)  # fmt: skip
            return {"next": "strategy", "base_sha": after, "refresh_tools": [], "harness_refreshed": True}
        if self.on_stack:
            self.on_stack(stacks, paths)
        return {"next": "strategy", "base_sha": after, "allowed_paths": paths, "stacks": stacks}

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
                "# Revisión del QE de tu versión anterior (hechos). Es tu única corrección: después la spec "
                "pasa a construirse sin otra revisión\n"
                f"{self._dump(feedback[-1])}\n"
                if feedback
                else ""
            )
        )
        try:
            res = self._call("po", prompt)
        except AgentError as exc:
            return {"round": rnd - 1, **self._agent_failure(state, exc, "specify")}
        assert isinstance(res.output, outputs.PoOutput)
        payload = res.output
        if payload.priority and not priority_quotes_ok(payload.priority, self.workspace.sources()):
            # La puntuación no decide nada (la cola ordena por Jira): sin cita válida se descarta, no bloquea.
            payload = payload.model_copy(update={"priority": None})
            self._event("priority_dropped", "orchestrator", rules.Decision("allow", "drop", "SPEC-6"))
        spec = RequirementsSpecification(
            envelope=self._envelope("C04", f"C04-{self.config.item}", "po", res, []), payload=payload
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
            "next": "gate"
            if not ver.ok or rnd >= self.config.max_rounds  # la corrección del PO no se vuelve a revisar
            else ("compare" if state.get("blind") else "blind"),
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
        if d.action == "strip_invalid":
            return self._strip_invalid(ver)
        if d.rule_id == "SPEC-10" and d.reasons:
            self._notify(
                "La especificación pasa a construirse con avisos: el agente de pruebas señaló estos puntos, "
                "el responsable de producto los corrigió una vez y no se ha vuelto a revisar:\n- "
                + "\n- ".join(d.reasons[:20])
            )
        nxt = {"allow": "bootstrap", "deny": "specify", "escalate": "escalate"}[d.outcome]
        return {"next": nxt, "escalation_reason": "; ".join(d.reasons)}

    def _strip_invalid(self, ver: VerificationResult) -> SliceState:
        """SPEC-9: en la ronda final se quitan los elementos que no pasan la verificación (p. ej. una cita
        que no está en la fuente) y la spec resultante pasa a construirse."""
        from factory.control_plane.spec_trim import strip_unsupported

        spec = self._spec()
        refs = {v.field.split(".")[0] for v in ver.violations}
        payload, removed = strip_unsupported(spec.payload, refs)
        if "priority" in refs:
            payload = payload.model_copy(update={"priority": None})
        trimmed = RequirementsSpecification(
            envelope=self._envelope(
                "C04", f"C04-{self.config.item}", "orchestrator", None, [spec.envelope.ref]
            ),
            payload=payload,
        )
        again = verify_spec(trimmed, self.workspace.sources())
        ok = again.ok and bool(payload.requirements)
        if not ok and (previous := self._last_valid_spec()) is not None:
            # La corrección del PO rompió la spec (FACT-8: criterio «AC-PLACEHOLDER», criterios en la rebanada
            # equivocada). La spec nunca bloquea (SPEC-10): se sigue con la última versión válida y avisos.
            kept = RequirementsSpecification(envelope=trimmed.envelope, payload=previous.payload)
            self.registry.publish(kept)
            d = rules.Decision("allow", "strategy", "SPEC-11", (
                f"la corrección del PO no es válida ({len(again.violations)} problemas); se sigue con la "
                f"versión anterior válida ({previous.envelope.ref})",
                *(f"{v.code}:{v.field}" for v in again.violations[:10])))  # fmt: skip
            self._event("spec_trim", "orchestrator", d, contract=kept.envelope.ref, removed=[])
            return {"next": "bootstrap", "spec_ok": True, "spec_violations": []}
        self.registry.publish(trimmed)
        d = rules.Decision(
            "allow" if ok else "escalate", "strategy" if ok else "escalate", "SPEC-9",
            tuple(f"quitado por no pasar la verificación: {r}" for r in removed)
            if ok else ("tras quitar lo que no pasa la verificación la spec no es válida",
                        *(f"{v.code}:{v.field}" for v in again.violations)),
        )  # fmt: skip
        self._event("spec_trim", "orchestrator", d, contract=trimmed.envelope.ref, removed=removed)
        if not ok:
            return {"next": "escalate", "escalation_reason": "; ".join(d.reasons)}
        if removed:
            self._notify("Quitado de la especificación por no tener respaldo literal en la fuente: "
                         + ", ".join(removed))  # fmt: skip
        return {"next": "bootstrap", "spec_ok": True, "spec_violations": []}

    def strategy(self, state: SliceState) -> SliceState:
        spec = self._spec()
        base = state.get("base_sha") or self._start_branch()  # antes del QE: la rama trae los contratos
        self._sync_contracts()
        n = state.get("strategy_attempts", 0) + 1
        prompt = (
            f"# Especificación aprobada (solo hechos)\n{self._dump(evaluator_view(spec))}\n\n"
            f"# Criterios que debes cubrir (todos, de todas las rebanadas)\n"
            f"{self._dump(sorted(spec.acceptance_criteria()))}\n\n"
            f"# Producto\n{self._dump(self._app_facts())}"
        )
        if state.get("strategy_problems"):
            prompt += (
                "\n\n# Tu estrategia anterior no pasó la verificación; corrige esto\n"
                f"{self._dump(state['strategy_problems'])}"
            )
        if (skipped := state.get("skipped_tests")) and any(
            str(t.get("detail") or "").startswith(SUITE_NOT_RUN) for t in skipped
        ):  # SUITE-1 (0.75.0)
            prompt += (
                "\n\n# Tu batería de pruebas NO LLEGÓ A EJECUTARSE: la app arrancó, pero pytest no dejó "
                "informe. No es fallo del código: el Developer no ve tus pruebas. Busca la causa en la "
                "salida "
                "de abajo y corrige tus ficheros. Por ejemplo: un error de sintaxis o de importación, una "
                "dependencia que no está en el kit del QE (Python 3.12, pytest, pytest-playwright, httpx, "
                "hypothesis, jsonschema), un conftest que falla, o una prueba que se cuelga sin tiempo "
                "límite.\n"
                f"{self._dump(skipped[:3])}"
            )
        elif (skipped := state.get("skipped_tests")) and any(
            str(t.get("detail") or "").startswith(NOT_COLLECTED) for t in skipped
        ):  # RUN-1 (0.101.0)
            prompt += (
                "\n\n# Estas pruebas tuyas NO SE EJECUTARON: no salen en los resultados, ni pasadas ni "
                "falladas. El ejecutor de pruebas no recoge su fichero. Comprueba qué nombres y carpetas "
                "busca (por ejemplo `*.test.ts` en la configuración de vitest, o `test_*.py` en pytest) y "
                "pon la prueba donde y como se recoja. No es fallo del código: el Developer no ve tus "
                "pruebas.\n"
                f"{self._dump(skipped)}"
            )
        elif skipped := state.get("skipped_tests"):  # SKIP-1 (0.71.0)
            prompt += (
                "\n\n# Estas pruebas tuyas se OMITEN (skipped) y dejan su requisito sin verificar. "
                "Nada falla: el Developer no ve tus pruebas y ningún cambio suyo puede hacer que se "
                "ejecuten. Corrígelas para que se ejecuten en esta fase y comprueben el criterio: quita la "
                "condición que las omite o prepara lo que necesitan. Si lo que miden solo se puede medir al "
                "pasar a producción (rendimiento con carga real), comprueba aquí lo que sí es medible en "
                "esta fase (p. ej. tamaño, número de peticiones, tiempos en la app local) y no dejes ninguna "
                "prueba omitida.\n"
                f"{self._dump(skipped)}"
            )
        if state.get("fixing_tests") and (found := state.get("test_findings")):  # FIX-12 (0.82.0)
            prompt += (
                "\n\n# Lo que el verificador encontró al ejecutar TUS pruebas contra la app (corrígelo)\n"
                "Cada fallo dice qué prueba, qué esperaba y qué pasó. «test»: la prueba no refleja la "
                "spec o no encuentra lo que busca; «environment»: la prueba necesita algo que su entorno "
                "no tiene (p. ej. /work no es un repositorio git: no uses git en las pruebas). No relajes "
                "lo que la spec pide.\n"
                f"{self._dump(found)}"
            )
        if state.get("fixing_tests") and (prior := self._prior_tests(state.get("test_findings") or [])):
            prompt += (  # PRIOR-1 (0.122.0)
                "\n\n# Pruebas de partes anteriores del producto que ya pasaron (de otros QE)\n"
                "Lo que la spec llama «de siempre» o «como antes» ya lo comprobaron estas pruebas: copia de "
                "ellas los textos exactos, las páginas y las marcas que usan, en vez de adivinarlos.\n"
                f"{prior}"
            )
        mine = self.workspace.hidden_test_files() if state.get("fixing_tests") else []
        if sum(len(f.content) for f in mine) > OWN_TESTS_LIMIT:
            mine = []  # demasiado para caber enteras: se corrige como antes, devolviéndolo todo
        if mine:
            # PATCH-1 (0.174.0, decisión de la persona): al corregir, el QE no veía sus propias pruebas y las
            # reescribía enteras de memoria (FACT-79: 12 llamadas, 28 USD; cada reescritura podía romper lo
            # que ya iba bien). Ahora las recibe y devuelve solo los ficheros que cambia.
            prompt += (
                "\n\n# Tus pruebas actuales (corrige sobre ellas)\n"
                "Cambia solo lo que haga falta para arreglar lo que se te indica. En `test_files` van todos "
                f"tus ficheros, como siempre, pero el que NO cambias lo devuelves con el contenido "
                f"`{UNCHANGED}` (solo ese signo) y la fábrica conserva el que ya tiene: no lo copies entero. "
                "El que cambias "
                "va completo. Un fichero que no devuelvas se borra. `strategy` va completa, con todos sus "
                "casos.\n" + "\n\n".join(f"## `{f.path}` (suite {f.suite})\n{f.content}" for f in mine)
            )
        if state.get("fixing_tests") and (pages := visual.page_map(self.workspace.hidden_dir / "visual")):
            prompt += (  # MAP-1 (0.116.0): en FACT-55 y FACT-56 las pruebas buscaban en la página equivocada
                "\n\n# Mapa real de la app (lo recorrió la fábrica en la última verificación)\n"
                "Cada página que sirve la app, con su título, encabezados y marcas data-testid. Abre la "
                "página donde está lo que pruebas y localiza solo con lo que aparece aquí (o con el papel "
                "accesible y el texto visible); no inventes rutas ni marcas.\n"
                f"{pages}"
            )
        if (blamed := state.get("qe_blamed")) and blamed.startswith(DIAGNOSED):  # DIAG-1 (0.171.0)
            prompt += (
                "\n\n# Diagnóstico comprobado: el fallo está en TUS pruebas, no en el código\n"
                "Quien mantiene la fábrica lo reprodujo ejecutando la app y tus pruebas. No es una "
                "hipótesis: corrige tus ficheros como se indica. No relajes lo que la spec pide.\n"
                f"{blamed.removeprefix(DIAGNOSED)}"
            )
        elif blamed:  # HELP-4 (0.79.0)
            prompt += (
                "\n\n# El Arquitecto ha revisado el código y dice que el fallo está en TUS pruebas, no en el "
                "código. Compruébalo y corrige tus ficheros si tiene razón; si la prueba es correcta, "
                "explícalo en tus notas. No relajes lo que la spec pide.\n"
                f"{blamed}"
            )
        if needed := state.get("app_tests_needed"):  # ACCEPT-5
            prompt += (
                "\n\n# El PO no acepta estos criterios porque ninguna prueba los comprueba CONTRA LA APP "
                "DESPLEGADA (suite blackbox). Añade para cada uno al menos una prueba de caja negra que lo "
                "compruebe en la app real. Si el comportamiento depende del tiempo (caducidades, horas), "
                "prepara la app con la configuración que la haga observable: fíjala en `app.env.json` de la "
                "suite blackbox (p. ej. una caducidad corta); si la app aún no la admite, la prueba debe "
                "fallar diciendo qué variable falta y el Developer la añadirá. No vale una prueba `native`.\n"
                f"{self._dump(needed)}"
            )
        if must := domains.uncovered(self.config.domain, self._domain_done()):  # DOMAIN-1 (0.136.0)
            prompt += (
                "\n\n# Pruebas obligatorias por el dominio del producto (DOMAIN-1)\n"
                "El producto aún no tiene estas pruebas. Cada una debe tenerla al menos un caso de prueba "
                "que la declare en `covers`. Si esta parte no la toca, cúbrela comprobando que lo ya hecho "
                "la cumple.\n" + "\n".join(f"- `{k}`: {v}" for k, v in must.items())
            )
        try:
            # LIGHT-1 (0.108.0, decisión de la persona): corregir sus pruebas lo hace el QE con Sonnet.
            # QEFIX-1 (0.113.0, decisión de la persona): la última corrección, con su modelo (Opus).
            last_fix = state.get("test_fixes", 0) >= MAX_TEST_FIXES
            # RETRY-1 (0.121.0, decisión de la persona): tras un rechazo de la fábrica, el intento siguiente
            # lo hace Opus (FACT-55: Sonnet repetía descuidos distintos y la parte se bloqueaba).
            cheap = state.get("fixing_tests") and not last_fix and n == 1
            res = self._call("qe_strategy", prompt, model=QE_FIX_MODEL if cheap else None)
        except AgentError as exc:
            return {"strategy_attempts": n, **self._agent_failure(state, exc, "strategy")}
        assert isinstance(res.output, outputs.StrategyOutput)
        res = dataclasses.replace(res, output=plain_test_paths(res.output))
        assert isinstance(res.output, outputs.StrategyOutput)
        if mine:  # PATCH-1: el fichero devuelto con «=» es el que ya estaba guardado
            saved = {(f.suite, f.path): f for f in mine}
            same = [saved.get((f.suite, f.path), f) if f.content.strip() == UNCHANGED else f
                    for f in res.output.test_files]  # fmt: skip
            res = dataclasses.replace(res, output=res.output.model_copy(update={"test_files": same}))
            assert isinstance(res.output, outputs.StrategyOutput)
        # NEWMARK-1: las marcas «que ya tenías» son las de la estrategia que se verificó, no las del intento
        # rechazado (se publica igual y el segundo intento se comparaba con el primero).
        marks_before = state.get("marks_before") if n > 1 else None
        if marks_before is None:
            marks_before = self._current_marks()
        given = res.output
        assert isinstance(given, outputs.StrategyOutput)
        res = dataclasses.replace(res, output=self._declare_marks(given))
        assert isinstance(res.output, outputs.StrategyOutput)
        located = self._locator_problems(res.output, bool(state.get("fixing_tests")), set(marks_before))
        py_files = {f.path: f.content for f in res.output.test_files if f.path.endswith(".py")}
        located += [  # UNDEF-1 (0.118.0); STAR-1 (0.154.0): con los `import *` de sus propios ficheros
            f"UNDEF-1 {f.path}: usa {', '.join(f'«{x}»' for x in names)} sin definirlo ni importarlo en el "
            "fichero; defínelo o impórtalo (si es un ayudante, en el mismo fichero o en uno que importes)"
            for f in res.output.test_files
            if f.path.endswith(".py") and (names := undefined_names(f.content, py_files))
        ]
        strat = QualityStrategy(
            envelope=self._envelope(
                "C08", f"C08-{self.config.item}", "qe_strategy", res, [spec.envelope.ref]
            ),
            payload=self._keep_coverage(resolve_criteria(res.output.strategy, spec), spec, state),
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
        # NEWMARK-1 (0.117.0): en FACT-55 el QE pidió tres veces, al corregir, marcas que la app no tiene
        # y la parte se bloqueó. Si en el segundo intento lo único que falla es eso, la fábrica acepta las
        # pruebas y el Developer pone las marcas (van en developer_view.test_hooks), en vez de bloquear.
        new_marks = bool(located) and all(p.startswith(NEW_MARK) for p in located)
        if state.get("fixing_tests") and ver.ok and new_marks and n >= 2:
            self._event("new_marks", "orchestrator", rule="NEWMARK-1", marks=located)
            self.workspace.write_hidden_tests(self._keep_passing_tests(res.output.test_files))
            return {"strategy_attempts": 0, "strategy_problems": [], "fixing_tests": False,
                    "next": "implement", "app_tests_needed": [], "skipped_tests": [], "qe_blamed": "",
                    "test_findings": [], "contracts_hash": self._contracts_hash()}  # fmt: skip
        if not ver.ok or located:
            problems = [f"{v.code} {v.field}: {v.message}" for v in ver.violations] + located
            # LOCATE-1: un tercer intento si lo único que falla es cómo localizan las pruebas
            if n >= MAX_STRATEGY_ATTEMPTS:  # RETRY-1: 3 intentos (antes 2, o 3 si solo fallaba LOCATE-1)
                return {
                    "strategy_attempts": n,
                    "next": "escalate",
                    "escalation_reason": "Estrategia del QE inválida dos veces: " + "; ".join(problems),
                }
            return {"strategy_attempts": n, "strategy_problems": problems, "next": "strategy",
                    "marks_before": marks_before}  # fmt: skip
        files = res.output.test_files
        if state.get("fixing_tests"):
            files = self._keep_passing_tests(files)
        self.workspace.write_hidden_tests(files)
        if state.get("fixing_tests") and (failing := self._rehearse(strat, state, n)):
            return {"strategy_attempts": n, "strategy_problems": failing, "next": "strategy",
                    "rehearsed": True, "marks_before": marks_before}  # fmt: skip
        if state.get("fixing_tests"):  # se corrigió un test: el código no cambia, se vuelve a verificar
            return {"strategy_attempts": 0, "strategy_problems": [], "fixing_tests": False, "next": "verify",
                    "rehearsed": False,
                    "app_tests_needed": [], "skipped_tests": [], "qe_blamed": "", "test_findings": [],
                    "contracts_hash": self._contracts_hash()}  # fmt: skip
        if gaps := domains.uncovered(
            self.config.domain,
            {c for tc in strat.payload.test_cases for c in tc.covers} | self._domain_done(),
        ):
            last = n >= MAX_STRATEGY_ATTEMPTS
            self._event("domain_tests", "orchestrator", rule="DOMAIN-1", missing=sorted(gaps), accepted=last)
            if not last:
                problems = [
                    f"DOMAIN-1 falta la prueba obligatoria `{k}` del dominio: {v}" for k, v in gaps.items()
                ]
                return {"strategy_attempts": n, "strategy_problems": problems, "next": "strategy",
                        "marks_before": marks_before}  # fmt: skip
        if unproved := self._prove(strat, n):
            return {"strategy_attempts": n, "strategy_problems": unproved, "next": "strategy",
                    "marks_before": marks_before}  # fmt: skip
        return {
            "contracts_hash": self._contracts_hash(),
            "strategy_attempts": 0,
            "strategy_problems": [],
            "next": "implement",
            "base_sha": base,
            "attempt": 0,
            "model_tier": state.get("model_tier", 0),
        }

    def _prove(self, strat: QualityStrategy, n: int) -> list[str]:
        """PROVE-1 (0.133.0, idea de gdd «probar la puerta antes de fiarse»): antes de que el Developer
        empiece, la app aún no tiene el cambio. Cada prueba nueva del QE debe fallar ahí; si pasa, no prueba
        nada. Las marcadas `preserves` comprueban lo que ya funcionaba y deben pasar. En el último intento se
        aceptan (queda apuntado). No en la primera parte del producto: aún no hay app."""
        if not self.config.gdd or self.config.needs_stack:
            return []
        outcome = {r.test_id: r.outcome for r in self.workspace.run_hidden(strat)}
        problems = []
        for tc in strat.payload.test_cases:
            got = outcome.get(tc.id)
            if got == "passed" and not tc.preserves:
                problems.append(f"PROVE-1 {tc.id}: pasa contra la app SIN el cambio, así que no prueba "
                                "nada nuevo. Hazla fallar sin el cambio, o márcala `preserves` si comprueba "
                                "algo que ya funcionaba y debe seguir igual")  # fmt: skip
            elif got in ("failed", "error") and tc.preserves:
                problems.append(f"PROVE-1 {tc.id}: marcada `preserves` pero falla sin el cambio: o lo que "
                                "comprueba no funcionaba ya, o la prueba está mal")  # fmt: skip
        self._event(
            "proof",
            "orchestrator",
            rule="PROVE-1",
            problems=len(problems),
            accepted=n >= MAX_STRATEGY_ATTEMPTS,
        )
        return problems if n < MAX_STRATEGY_ATTEMPTS else []

    def _rehearse(self, strat: QualityStrategy, state: SliceState, n: int) -> list[str]:
        """REHEARSE-1 (0.130.0, decisión de la persona): en FACT-55 y FACT-58 cada corrección del QE arreglaba
        un fallo de lógica de su prueba y metía otro; cada vuelta costaba ~20 min, un verificador y un
        desbloqueo. Ahora la corrección se ensaya contra la app arrancada antes de darla por buena: si algo
        falla, el QE ve el resultado y lo arregla en el intento siguiente, sin pasar por el verificador.
        Solo las pruebas que el QE estaba corrigiendo; una vez por vuelta, y nunca en el último intento."""
        if state.get("rehearsed") or n >= MAX_STRATEGY_ATTEMPTS:
            return []
        blamed = {str(t.get("test_id")) for t in state.get("test_findings") or []}
        results = self.workspace.run_hidden(strat)
        bad = [r for r in results if r.outcome in ("failed", "error") and r.test_id in blamed]
        if not bad:
            return []
        self._event("rehearsal", "orchestrator", rule="REHEARSE-1", failed=[r.test_id for r in bad])
        return [
            "REHEARSE-1 ensayo de tu corrección contra la app arrancada: estas pruebas fallan. Revisa la "
            "lógica de cada una (cómo lee la página, qué compara, cuánto espera). Si de verdad el fallo es "
            "de la app y no de tu prueba, entrégala igual: la verá el verificador.",
            *(f"{r.test_id} ({r.outcome}): {' '.join((r.detail or '').split())[:800]}" for r in bad),
        ]

    def _keep_app_env(self, files: list[outputs.HiddenTestFile]) -> list[outputs.HiddenTestFile]:
        """KEEP-3 (0.126.0, decisión de la persona): en FACT-55 una corrección del QE rehízo sus pruebas y
        quitó `app.env.json`, que bajaba la caché de la app de 1 hora a 3 segundos: sus pruebas cambiaban los
        datos y nunca los veían aparecer. Si una corrección quita la configuración de la app que ya había,
        se conserva la anterior; el QE puede cambiarla, pero no perderla sin querer."""
        old = self.workspace.hidden_dir / "blackbox" / APP_ENV_FILE
        if not old.is_file() or any(f.suite == "blackbox" and f.path == APP_ENV_FILE for f in files):
            return files
        self._event("app_env_kept", "orchestrator", rule="KEEP-3", path=APP_ENV_FILE)
        kept = outputs.HiddenTestFile(path=APP_ENV_FILE, content=old.read_text(encoding="utf-8"))
        return [*files, kept]

    def _keep_passing_tests(self, files: list[outputs.HiddenTestFile]) -> list[outputs.HiddenTestFile]:
        """KEEP-1 (0.113.0, decisión de la persona): en FACT-55 la primera corrección del QE arregló TC-IPC-1
        y la segunda lo volvió a romper. KEEP-2 (0.116.0): rechazar la corrección entera bloqueó FACT-56
        (el QE insistió dos veces en tocar TC-CRUCE-8). Ahora la fábrica deja tal cual, sin rechazar nada, la
        función de cada caso que ya pasaba (ficheros Python de caja negra; los ayudantes sí se pueden
        tocar)."""
        files = self._keep_app_env(files)
        try:
            report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        except Exception:  # noqa: BLE001 - sin verificación anterior no hay nada que proteger
            return files
        passing = [tc_key(t.test_id) for t in report.payload.test_results if t.outcome == "passed"]
        old_dir = self.workspace.hidden_dir / "blackbox"
        if not passing or not old_dir.is_dir():
            return files
        old = {str(p.relative_to(old_dir)): p.read_text(encoding="utf-8") for p in old_dir.rglob("*.py")}
        keys = [re.compile(rf"(?:^|_){re.escape(k)}(?:_|$)") for k in passing]
        before, after = (
            test_functions(old),
            test_functions(
                {f.path: f.content for f in files if f.suite == "blackbox" and f.path.endswith(".py")}
            ),
        )
        kept: dict[str, set[str]] = {}
        # GONE-1 (0.125.0): en FACT-55 el QE pasó sus casos a otro fichero y KEEP-2 resucitó el antiguo
        # entero, con un doble que ya no existe: sus casos fallaron al preparar y gastaron dos correcciones.
        # Un fichero que el QE quitó no vuelve; solo se protege lo que sigue en un fichero que mantiene.
        new = {f.path: i for i, f in enumerate(files) if f.suite == "blackbox"}
        for name, src in before.items():
            path, fn = name.split("::")
            if path in new and any(k.search(fn.lower()) for k in keys) and after.get(name) != src:
                kept.setdefault(path, set()).add(fn)
        if not kept:
            return files
        out = list(files)
        siblings = {f.path: f.content for f in files if f.suite == "blackbox" and f.path.endswith(".py")}
        for path, names in kept.items():
            i = new[path]
            content = restore_functions(out[i].content, old[path], names)
            if set(undefined_names(content, siblings)) - set(undefined_names(out[i].content, siblings)):
                continue  # UNDEF-1: lo restaurado usa ayudantes que el QE ya quitó; se deja su versión
            out[i] = out[i].model_copy(update={"content": content})
        self._event(
            "tests_kept",
            "orchestrator",
            rule="KEEP-2",
            kept=sorted(f"{p}::{n}" for p in kept for n in kept[p]),
        )
        return out

    def _prior_tests(self, findings: list[dict[str, Any]], limit: int = PRIOR_CHARS) -> str:
        """PRIOR-1 (0.122.0): en FACT-55 la prueba buscaba el aviso de cambios por la palabra «cambio» y el de
        último dato por «último dato», que también está en las fichas: el QE no sabía el texto «de siempre».
        Las pruebas de FACT-43, que ya pasaron, lo tenían. Se le dan las de partes anteriores que más se
        parecen a lo que falla (por las palabras de los hallazgos), hasta `limit` caracteres."""
        words = {w for w in re.findall(r"[a-záéíóúñü]{5,}", json.dumps(findings, ensure_ascii=False).lower())}
        own = self.workspace.hidden_dir.resolve()
        scored: list[tuple[int, Path]] = []
        for f in own.parent.glob("*/blackbox/**/*.py"):
            if own in f.resolve().parents or f.name == visual.TEST_FILE:
                continue
            try:
                text = f.read_text(encoding="utf-8").lower()
            except (OSError, UnicodeDecodeError):
                continue
            if (score := sum(w in text for w in words)) > 0:
                scored.append((score, f))
        out, used = [], 0
        for _, f in sorted(scored, key=lambda x: (-x[0], str(x[1]))):
            text = f.read_text(encoding="utf-8")
            if used + len(text) > limit:
                continue
            out.append(f"## {f.relative_to(own.parent)}\n{text}")
            used += len(text)
        return "\n".join(out)

    def _keep_coverage(
        self, payload: QualityStrategyPayload, spec: RequirementsSpecification, state: SliceState
    ) -> QualityStrategyPayload:
        """CITE-2 (0.119.0) y COVER-1 (0.120.0): al corregir, el QE a veces reescribe la estrategia y deja un
        criterio sin casos (FACT-55: AC-IPC-3-1, «estrategia inválida dos veces»). Los casos de la estrategia
        verificada para los criterios que se quedan sin ninguno se conservan."""
        if not state.get("fixing_tests"):
            return payload
        try:
            before = self._strategy().payload.test_cases
        except Exception:  # noqa: BLE001 - sin estrategia anterior no hay nada que conservar
            return payload
        covered = {tc.spec_trace.acceptance_criterion for tc in payload.test_cases}
        ids = {tc.id for tc in payload.test_cases}
        acs = spec.acceptance_criteria()
        kept = [tc for tc in before if tc.spec_trace.acceptance_criterion in acs
                and tc.spec_trace.acceptance_criterion not in covered and tc.id not in ids]  # fmt: skip
        if not kept:
            return payload
        self._event("coverage_kept", "orchestrator", rule="COVER-1", cases=[tc.id for tc in kept])
        return payload.model_copy(update={"test_cases": [*payload.test_cases, *kept]})

    def _current_marks(self) -> list[str]:
        """Las marcas que ya existen: las que pidió la estrategia verificada y, MARKS-2 (0.120.0), las que la
        app ya tiene según su mapa (FACT-55: «tabla-ipc» estaba en la app y se rechazó como nueva)."""
        try:
            asked = {h.test_id for h in self._strategy().payload.developer_view.test_hooks}
        except Exception:  # noqa: BLE001 - sin estrategia anterior no hay marcas puestas
            asked = set()
        return sorted(asked | visual.page_marks(self.workspace.hidden_dir / "visual"))

    def _declare_marks(self, out: outputs.StrategyOutput) -> outputs.StrategyOutput:
        """MARK-AUTO-1 (0.139.0): en FACT-55 y FACT-62 el QE usó en sus pruebas una marca data-testid sin
        declararla en developer_view.test_hooks, y la estrategia se rechazó hasta bloquear la parte. La
        declara la fábrica: si la app aún no la tiene, es nueva y la pone el Developer (NEWMARK-1)."""
        from factory.contracts.models import TestHook
        from factory.control_plane.verifiers.locators import declared, used_marks

        view = out.strategy.developer_view
        have = {h.test_id for h in view.test_hooks}
        files = [(f.path, f.content) for f in out.test_files if f.suite == "blackbox"]
        # MARK-FAMILY-1 (0.157.0): una marca que la prueba compone («leyenda-entrada-%s») se declara como
        # familia, por su prefijo: FACT-75 se bloqueó porque no se podía declarar ni dejaba de rechazarse.
        added = [TestHook(test_id=m, marks=(f"familia de marcas: la prueba {p} compone «{m}» + un valor; "
                                            "cada elemento lleva data-testid con ese prefijo y su valor"
                                            if m.endswith("-") else
                                            f"lo que la prueba {p} localiza con la marca «{m}»"))
                 for m, p in used_marks(files).items()
                 if not declared(m, have) and VALID_MARK.match(m)]  # fmt: skip
        if not added:
            return out
        self._event("marks_declared", "orchestrator", rule="MARK-AUTO-1", marks=[h.test_id for h in added])
        view = view.model_copy(update={"test_hooks": [*view.test_hooks, *added]})
        return out.model_copy(update={"strategy": out.strategy.model_copy(update={"developer_view": view})})

    def _locator_problems(self, out: outputs.StrategyOutput, fixing: bool, before: set[str]) -> list[str]:
        """LOCATE-1 (0.84.0): las pruebas de caja negra no localizan por detalles internos de la página."""
        hooks = {h.test_id for h in out.strategy.developer_view.test_hooks}
        files = [(f.path, f.content) for f in out.test_files if f.suite == "blackbox"]
        problems = fragile_locators(files, hooks)
        from factory.control_plane.verifiers.locators import declared

        if fixing:  # al corregir pruebas el código no cambia: no puede pedir marcas que aún no existen
            problems += [f"{NEW_MARK} «{h}» es nueva: al corregir tus pruebas el código no cambia, así que "
                         "solo puedes usar las marcas que ya tenías, el papel accesible o el texto visible"
                         + _closest(h, before)
                         for h in sorted(hooks - before) if not declared(h, before)]  # fmt: skip
        return problems

    def _contracts_section(self) -> str:
        """0.46.0: el contrato real grabado de cada dependencia, para no inventarse el servicio."""
        from factory.quality.container_harness import CONTRACT_RULE, read_contracts

        contracts = read_contracts(self.workspace.repo)
        if not contracts:
            return ""
        return f"\n# Dependencias: contrato real grabado\n{CONTRACT_RULE}\n{self._dump(contracts)}\n"

    def _last_submission(self) -> dict[str, Any]:
        try:
            sub = self.registry.get_typed(ImplementationSubmission, f"C09-{self.config.item}").payload
        except Exception:  # noqa: BLE001 - aún no hay entrega anterior
            return {}
        return {"disputes": [d.model_dump() for d in sub.disputes], "notes": sub.notes}

    def _architect_help(self, state: SliceState) -> tuple[str, SliceState]:
        """HELP-1: tras cada fallo, el Architect mira el código y los motivos y guía al Developer.
        HELP-2: lo que el Developer no puede arreglar lo escala el Architect al orquestador, que decide con
        sus reglas (el Developer sigue con sus intentos). HELP-3: solo concede ficheros que el Developer
        puede tener."""
        from factory.products import developer_paths_ok

        discarded = state.get("discarded")
        last = {} if discarded else self._last_submission()
        prompt = (
            f"# Especificación (solo hechos)\n{self._dump(evaluator_view(self._spec()))}\n\n"
            f"# Ficheros que puede escribir el Developer\n{self._dump(list(self._allowed(state)))}\n"
            + (f"\n{std}" if (std := developer_standards(self.workspace.repo)) else "")
            + (f"\n{les}" if (les := developer_lessons(self.workspace.repo)) else "")
            + self._contracts_section()
            + (f"\n# Fallos a corregir\n{self._dump(state['behaviors'])}\n" if state.get("behaviors") else "")
            + (
                f"\n# Su entrega anterior no pasó la comprobación de lo declarado\n"
                f"{self._dump(state['submission_problems'])}\n"
                if state.get("submission_problems")
                else ""
            )
            + (f"\n# Lo que dijo el Developer en su entrega anterior\n{self._dump(last)}\n" if last else "")
            + (f"\n{DISCARDED_NOTE}\n{self._dump(discarded)}\n" if discarded else "")
        )
        try:
            res = self._call("architect_help", prompt, cwd=True)
        except AgentError as exc:  # sin ayuda se sigue: el Developer ya tiene los motivos
            self._event("architect_help_failed", "orchestrator", error=str(exc)[:300])
            return "", {}
        assert isinstance(res.output, outputs.ArchitectHelpOutput)
        o = res.output
        update: SliceState = {}
        granted = [x for x in o.extra_paths if x not in self._allowed(state) and not developer_paths_ok([x])]
        if granted:
            update["allowed_paths"] = [*self._allowed(state), *granted]
        self._event(
            "architect_help", "orchestrator",
            rules.Decision("allow", "help", "HELP-1", tuple(o.instructions[:5])),
            granted=granted, refused=[x for x in o.extra_paths if developer_paths_ok([x])],
        )  # fmt: skip
        if o.escalate and o.qe_tests_wrong and state.get("test_fixes", 0) < MAX_TEST_FIXES:
            # HELP-4 (0.79.0): el Arquitecto culpa a las pruebas del QE. Antes solo se anotaba (HELP-2) y el
            # Developer, que no las ve, seguía gastando intentos: FACT-22, FACT-23 y FACT-24.
            to_qe = rules.Decision("allow", "fix_test", "HELP-4", (o.escalate,))
            self._event("architect_escalation", "orchestrator", to_qe)
            update["architect_escalation"] = o.escalate
            update["qe_blamed"] = o.escalate
        elif o.escalate:
            noted = rules.Decision("deny", "noted", "HELP-2", (o.escalate,))
            self._event("architect_escalation", "orchestrator", noted)
            update["architect_escalation"] = o.escalate
        text = (
            "\n# Ayuda del Arquitecto (síguela)\n"
            f"Diagnóstico: {o.diagnosis}\n"
            + "".join(f"- {x}\n" for x in o.instructions)
            + (f"Ahora también puedes escribir: {', '.join(granted)}\n" if granted else "")
        )
        return text, update

    def implement(self, state: SliceState) -> SliceState:
        synced = self._sync_contracts()
        if state.get("contracts_hash", "") != self._contracts_hash():  # el QE aún no lo usó: rehace con él
            self._event("contracts_synced", "orchestrator")
            return {"next": "strategy", "head_sha": self.workspace.head()}
        if synced:  # volvió a la rama (p. ej. tras volver a una entrega anterior): sin rehacer nada
            state = {**state, "head_sha": self.workspace.head()}
        spec, strat = self._spec(), self._strategy()
        attempt = state.get("attempt", 0) + 1
        takeover = bool(state.get("architect_takeover"))  # 0.47.0: el Arquitecto programa él mismo
        model = None if takeover else rules.MODEL_LADDER[state.get("model_tier", 0)]
        failed_before = state.get("behaviors") or state.get("submission_problems")
        help_text, helped = self._architect_help(state) if failed_before and not takeover else ("", {})
        if blamed := helped.pop("qe_blamed", None):  # HELP-4: corrige el QE, sin gastar intento del Developer
            return {
                **helped, "next": "strategy", "fixing_tests": True,
                "test_fixes": state.get("test_fixes", 0) + 1, "skipped_tests": [], "qe_blamed": blamed,
            }  # fmt: skip
        state = {**state, **helped}
        prompt = (
            f"# Especificación (solo hechos)\n{self._dump(evaluator_view(spec))}\n\n"
            f"# Qué tests escribes tú\n{self._dump(strat.payload.developer_view.model_dump())}\n\n"
            f"# Ficheros que puedes escribir\n{self._dump(list(self._allowed(state)))}\n"
            + self._design_guide()
            + (f"\n{std}" if (std := developer_standards(self.workspace.repo)) else "")
            + (f"\n{les}" if (les := developer_lessons(self.workspace.repo)) else "")
            + (
                "\n# Dependencias externas (obligatorio): la app lee la URL de cada una de su variable "
                "de entorno, sin valor fijo en el código; en las pruebas apuntará a otro servidor\n"
                f"{self._dump(deps)}\n"
                if (deps := read_dependencies(self.workspace.repo))
                else ""
            )
            + self._contracts_section()
            + (
                f"\n# Fallos a corregir (comportamiento)\n{self._dump(state['behaviors'])}\n"
                if state.get("behaviors")
                else ""
            )
            + (
                "\n# Tu entrega anterior no pasó la verificación; corrige esto. Declara en files_changed "
                "TODO lo cambiado en este intento, también lo que ya escribiste en la entrega anterior "
                "(sigue en la rama)\n"
                f"{self._dump(state['submission_problems'])}\n"
                if state.get("submission_problems")
                else ""
            )
            + (f"\n{DISCARDED_NOTE}\n" if state.get("discarded") else "")
            + help_text
        )
        try:
            res = self._call("architect_fix" if takeover else "developer", prompt, model=model, cwd=True,
                             write_paths=self._allowed(state))  # fmt: skip
        except AgentError as exc:
            return {"attempt": attempt - 1, **helped, **self._agent_failure(state, exc, "implement")}
        assert isinstance(res.output, outputs.DeveloperOutput)
        o = res.output
        self.workspace.discard_untracked(scratch_paths(self.workspace.repo))  # mediciones y web construida
        cid = f"C09-{self.config.item}"
        head = self.workspace.commit_all(
            role="architect" if takeover else "developer",
            item=self.config.item,
            message=f"{self.config.item}: implementación ({'Arquitecto, ' * takeover}intento {attempt})",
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
        ver = verify_submission(sub, self.workspace.repo, allowed_paths=self._allowed(state),
                                earlier=state.get("claimed") or ())  # fmt: skip
        claimed = sorted({*(state.get("claimed") or ()), *(f.path for f in o.files_changed)})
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
            problems = [f"{v.code}: {v.message}" for v in ver.violations]
            if nxt == "escalate" and not takeover and self._architect_left(state):
                # ARCH-1 (0.51.0): también al agotar las entregas mal declaradas, antes de bloquear
                n = state.get("architect_attempts", 0) + 1
                why = (f"entregas mal declaradas; Arquitecto {n} de {self.config.architect_attempts}",)
                self._event("architect_takeover", "orchestrator",
                            rules.Decision("allow", "architect_fix", "ARCH-1", why))  # fmt: skip
                return {
                    **helped, "attempt": attempt - 1, "false_claims": 0, "claimed": claimed,
                    "head_sha": state.get("head_sha") or state["base_sha"], "next": "implement",
                    "submission_problems": problems, "architect_takeover": True, "architect_attempts": n,
                }  # fmt: skip
            return {
                **helped,
                # Repetir por una entrega mal declarada no gasta intentos del Developer: esos son para
                # arreglar lo que falla la verificación (FACT-2, 0.26.0). Las afirmaciones falsas tienen su
                # propio límite (tabla de excepciones, EX-03).
                "attempt": attempt - 1,
                "false_claims": false_claims,
                "claimed": claimed,
                # La repetición se compara con el mismo punto de partida: lo ya escrito en la entrega
                # rechazada sigue en la rama y cuenta como parte de este intento.
                "head_sha": state.get("head_sha") or state["base_sha"],
                "next": nxt,
                "submission_problems": problems,
                "escalation_reason": "Entregas del Developer que no pasan la verificación: "
                + "; ".join(problems[:20]),
            }
        lesson = getattr(o, "lesson", "").strip() if takeover else ""
        self._start_preflight(head)
        # LIGHT-3 (0.108.0, decisión de la persona): si solo se arreglaba estilo, cobertura o mutación sobre
        # una entrega que el QE ya aprobó, se vuelve a la prueba previa sin repetir la caja negra (~15 min
        # por vuelta en FACT-43). Lo que haga la app lo vuelve a comprobar la CI al integrar.
        nxt_step = "acceptance" if state.get("quality_only") else "verify"
        if nxt_step == "acceptance" and PROTECTED in self._zones(state, head):
            # ZONE-1 (0.135.0, idea de gdd): en la zona protegida no hay atajo; la caja negra se repite
            self._event("zone_protected", "orchestrator", rule="ZONE-1", sha=head)
            nxt_step = "verify"
        if nxt_step == "acceptance":
            self._event("quality_only_fix", "orchestrator", rule="LIGHT-3", sha=head)
        return {
            **helped, "attempt": attempt, "head_sha": head, "next": nxt_step, "second_opinion": None,
            "quality_only": False,
            "discarded": None, **({"architect_lesson": lesson} if lesson else {}),
            "submission_problems": [], "claimed": [],
        }  # fmt: skip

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
        failing = any(r.outcome in ("failed", "error") for r in results)
        if failing and (src := self.workspace.hidden_sources()):
            prompt += f"\n\n# Código de los tests y de sus dobles (VER-1; el Developer no lo verá)\n{src}"
        # GREEN-1 (0.173.0, decisión de la persona): si todas las pruebas se ejecutaron y pasaron y todos los
        # requisitos quedan verificados, el veredicto sale de la herramienta, sin agente. De FACT-54 a FACT-79
        # el verificador costó 113 USD en 266 llamadas, muchas solo para leer un informe en verde. La segunda
        # opinión (otro juez) y cualquier fallo, error u omisión siguen yendo al agente.
        green = (
            self.config.green_fast
            and role_tag == "qe_verifier"
            and bool(results)
            and all(r.outcome == "passed" for r in results)
            and bool(req_results)
            and all(r.status == "VERIFIED_PASSED" for r in req_results)
        )
        res: AgentResult | None = None
        if green:
            verdict = outputs.VerifierOutput(
                recommendation="PASS",
                reasoning=f"GREEN-1: las {len(results)} pruebas se ejecutaron y pasaron; los "
                f"{len(req_results)} requisitos quedan verificados. Veredicto de la herramienta, sin agente.",
            )
            self._event("verified_without_agent", "orchestrator", rule="GREEN-1", tests=len(results))
        else:
            shots_dir = self.workspace.hidden_dir / FAILURES_DIR
            shots = sorted(p.name for p in shots_dir.glob("*.png")) if failing else []
            if shots:
                # EYES-1 (0.174.0, decisión de la persona): en FACT-79 la prueba decía «las barras no cambian»
                # y la app las había cambiado bien; el verificador solo tenía el mensaje de la prueba y culpó
                # al código durante cuatro rondas. Ahora ve lo que la app mostraba en el momento del fallo.
                prompt += (
                    "\n\n# La app en el momento de cada fallo (EYES-1)\n"
                    f"En tu carpeta de trabajo tienes {', '.join(shots)}: la página tal como estaba cuando "
                    "falló la prueba de ese nombre. Ábrelas con Read antes de decidir de quién es el fallo. "
                    "Si la captura muestra lo que la prueba dice que falta o que no cambió, la app está bien "
                    "y el fallo es de la prueba (`root_cause_phase: test`): suele medir antes de tiempo, "
                    "buscar donde no es o leer mal el texto. Si la captura confirma lo que dice la prueba, "
                    "es del código."
                )
            try:
                res = self._call("qe_verifier", prompt, model=judge_model, at=shots_dir if shots else None)
            except AgentError as exc:
                return None, VerificationResult(), self._agent_failure(state, exc, "verify")
            assert isinstance(res.output, outputs.VerifierOutput)
            verdict = res.output
        report = QualityEvidenceReport(
            envelope=self._envelope("C10", cid, role_tag, res, [spec.envelope.ref]),
            payload=QualityEvidenceReportPayload(
                mode="reverification" if state.get("attempt", 1) > 1 else "verification",
                commit_sha=state["head_sha"],
                test_results=results,
                requirement_results=req_results,
                harness_completed_at=harness_at,
                code_first_read_at=self.clock(),
                findings=verdict.findings,
                recommendation=verdict.recommendation,
                reasoning=verdict.reasoning,
            ),
        )
        ver = verify_evidence(report, spec, strat, state["head_sha"])
        self.registry.publish(report)
        if self.config.gdd:  # GATE-FIG-1 (0.131.0): cada requisito juzgado, con su código y su juez
            judge = judge_of(self.workspace.hidden_dir)
            for r in req_results:
                self._gate_run(
                    f"QE {r.requirement_id}", r.status == "VERIFIED_PASSED", state["head_sha"], judge
                )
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
        results = report.payload.requirement_results
        green = sum(r.status == "VERIFIED_PASSED" for r in results)
        self._progress(tests_pct(green, len(results)), f"{green}/{len(results)} requisitos en verde")
        return {"next": "gate", "previous_findings": found, "repeated_finding": repeated}

    def gate(self, state: SliceState) -> SliceState:
        report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        spec, strat = self._spec(), self._strategy()
        ver = verify_evidence(report, spec, strat, state["head_sha"])
        d = rules.merge_gate(report, ver, second_opinion=state.get("second_opinion"))  # type: ignore[arg-type]
        if d.action != "merge" and (why := self._verified_at_release(report, ver)):
            d = rules.Decision("allow", "merge", "REL-3", why)
        elif d.action != "merge" and (deferred := self._deferred_to_release(report, ver)):
            d = rules.Decision("allow", "merge", "SKIP-2", ("se comprueba al pasar a pro",))
            self._event("deferred_to_release", "orchestrator", d, tests=deferred)
        self._event("merge_gate", "orchestrator", d)
        nxt = {
            "merge": "merge",
            "remediate": "remediate",
            "second_verification": "second_verification",
            "escalate": "escalate",
        }[d.action]
        return {"next": nxt, "escalation_reason": "; ".join(d.reasons)}

    def _verified_at_release(self, report: QualityEvidenceReport, ver: Any) -> tuple[str, ...]:
        """REL-3 (0.67.0): el arreglo de un paso a producción que falló SOLO por rendimiento (p. ej. la
        memoria en la prueba de resistencia de FACT-1) no se puede comprobar en dev: esas pruebas solo corren
        al pasar a pro. El QE lo marcaba «no verificado» sin fin. Si todo lo que sí se ejecutó pasa, se
        entrega y lo juzga la CI del paso a producción, que se repite entera."""
        from factory.quality.standalone_evaluator import PERF_METRICS

        parent, sep, n = self.config.item.rpartition("-fix")
        if not sep or not n.isdigit():
            return ()
        item = self.config.item
        events = reversed(self.registry.events(parent))
        mine = (e["data"] for e in events if e["kind"] == "release_failed")
        failed = next((d.get("failures") or [] for d in mine if d.get("fix_item") == item), [])
        names = [f.removeprefix("trinquete ").split(":")[0].split()[0] for f in failed]
        if not names or not all(m in PERF_METRICS for m in names):
            return ()
        p = report.payload
        if not ver.ok or p.canaries.detected < p.canaries.injected:
            return ()
        if any(r.status == "VERIFIED_FAILED" for r in p.requirement_results):
            return ()
        if not p.test_results or any(t.outcome in ("failed", "error") for t in p.test_results):
            return ()
        what = ", ".join(sorted(set(names)))
        return (f"solo se mide al pasar a pro ({what}): lo juzga la CI de la release",)

    def _deferred_to_release(self, report: QualityEvidenceReport, ver: Any) -> list[dict[str, Any]]:
        """SKIP-2 (0.72.0, decisión de la persona): el QE ya corrigió MAX_TEST_FIXES veces una prueba que se
        sigue omitiendo, y todo lo demás pasa. Lo que no se puede medir en dev (FACT-19: «≤ 1,10 × la versión
        anterior», sin la versión anterior a mano) se aplaza al paso a pro en vez de bloquear la historia.
        Se cuenta por eventos, no por el estado: así vale también tras reanudar."""
        p = report.payload
        if not ver.ok or p.canaries.detected < p.canaries.injected:
            return []
        fixes = sum(e["kind"] == "skipped_tests" for e in self.registry.events(self.config.item))
        if fixes < MAX_TEST_FIXES:
            return []
        deferred = self._skipped_only(report)
        # DEFER-1 (0.123.0): en FACT-55 ninguna prueba se ejecutó (el ejecutor no recogió el fichero) y SKIP-2
        # lo aplazó todo a pro: la parte se integró con 0 requisitos verificados y la CI la paró. Solo se
        # aplaza lo omitido a propósito, nunca lo que no llegó a ejecutarse, y nunca sin nada verificado.
        if any(str(t.get("detail") or "").startswith(NOT_COLLECTED) for t in deferred):
            return []
        if not any(r.status == "VERIFIED_PASSED" for r in report.payload.requirement_results):
            return []
        return deferred

    @staticmethod
    def _suite_not_run(report: QualityEvidenceReport) -> list[dict[str, Any]]:
        """SUITE-1 (0.75.0): la app arrancó, pero la batería del QE no llegó a ejecutarse (sin informe). Es
        cosa de las pruebas del QE, no del código: FACT-22 volvía al Developer, que no las ve."""
        p = report.payload
        if any(t.outcome == "failed" for t in p.test_results):
            return []
        errors = [t for t in p.test_results if t.outcome == "error"]
        if not errors or not all((t.detail or "").startswith(SUITE_NOT_RUN) for t in errors):
            return []
        return [{"test_id": t.test_id, "detail": t.detail} for t in errors]

    def _skipped_only(self, report: QualityEvidenceReport) -> list[dict[str, Any]]:
        """Pruebas omitidas cuando son lo único que impide verificar (sin fallos ni errores). SKIP-1.
        RUN-1 (0.101.0): también las que la estrategia declara y no salen en los resultados, ni pasadas ni
        falladas: el ejecutor no las recogió (FACT-40: un `.spec.ts` que la suite no busca). Las arregla el
        QE; el Developer no las ve y gastó sus intentos en balde."""
        p = report.payload
        if any(r.status == "VERIFIED_FAILED" for r in p.requirement_results):
            return []
        unverified = {r.requirement_id for r in p.requirement_results if r.status == "NOT_VERIFIED"}
        if not unverified:
            return []
        if any(t.outcome in ("failed", "error") for t in p.test_results):
            return []
        found = [{"test_id": t.test_id, "detail": t.detail} for t in p.test_results if t.outcome == "skipped"]
        ran = {t.test_id for t in p.test_results}
        try:
            cases = self._strategy().payload.test_cases
        except Exception:  # noqa: BLE001 - sin estrategia guardada no hay nada que comparar
            cases = []
        return found + [
            {"test_id": c.id, "detail": f"{NOT_COLLECTED} ({c.path})"}
            for c in cases
            if c.id not in ran and unverified & set(c.requirement_ids)
        ]

    def second_verification(self, state: SliceState) -> SliceState:
        # Otro QE: sesión nueva y otro modelo, sin ver el primer informe.
        report, _, failure = self._evidence(
            state, rules.FABLE, "qe_verifier_2", f"C10-{self.config.item}-second"
        )
        if report is None:
            return failure
        return {"next": "gate", "second_opinion": report.payload.recommendation}

    def remediate(self, state: SliceState) -> SliceState:
        report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        causes = frozenset(f.root_cause_phase for f in report.payload.findings)
        failed = sum(r.status == "VERIFIED_FAILED" for r in report.payload.requirement_results)
        skipped = self._skipped_only(report) or self._suite_not_run(report)
        if skipped:
            # SKIP-1 (0.71.0): nada falla, pero una prueba del QE se omite y deja su requisito sin
            # verificar. El Developer no ve las pruebas del QE: ningún cambio suyo la hace ejecutarse
            # (FACT-19 se bloqueó así, tras 2 intentos del Developer y 2 del Arquitecto). La arregla el QE.
            causes = frozenset({"test"})
            self._event("skipped_tests", "orchestrator", tests=[t["test_id"] for t in skipped])
        before = state.get("previous_failed")
        behaviors = [f.behavior.model_dump() for f in report.payload.findings]
        best = state.get("best") or {}
        tests = self._tests_hash()
        if best and best.get("tests") != tests:
            # FIX-10: la «mejor» se midió con otras pruebas (el QE las rehízo): no sirve de referencia. Si no,
            # FIX-9 devolvía el código a ella con sus fallos viejos y el Developer no veía los nuevos.
            self._event("best_discarded", "orchestrator", best_failed=best.get("failed"), sha=best.get("sha"))
            best, before = {}, None
        if not best or failed <= best["failed"]:
            best = {"failed": failed, "sha": state["head_sha"], "behaviors": behaviors, "tests": tests}
        d = rules.remediation_step(
            attempt=state["attempt"],
            max_attempts=self.config.max_attempts,
            model_tier=state.get("model_tier", 0),
            has_design=self.config.has_design,
            root_causes=causes,
            repeated_finding=state.get("repeated_finding", False),
            improved=before is not None and failed < before,
            extra_used=state.get("extra_rounds", 0),
            regressed=failed > best["failed"],
        )
        self._event("remediation", "orchestrator", d)
        match d.action:
            case "rollback":  # se sigue desde la mejor entrega, con sus fallos
                discarded = {
                    "requisitos_en_rojo": failed,
                    "requisitos_en_rojo_de_la_mejor": best["failed"],
                    "fallos_que_provocó": behaviors[:10],
                    "lo_que_dijo_el_developer": self._last_submission(),
                }
                self.workspace.reset_to(best["sha"])
                # 0.46.1: la mejor puede ser anterior al contrato grabado; se conserva sin rehacer las
                # pruebas del QE (ya lo usan): si no, cada vuelta atrás reiniciaba los intentos sin fin.
                if self._sync_contracts():
                    best = {**best, "sha": self.workspace.head()}  # el QE ya lo conoce: no rehace nada
                final = state["attempt"] + 1 >= self.config.max_attempts
                extra = int(state["attempt"] >= self.config.max_attempts)
                tier = state.get("model_tier", 0)
                return {
                    "next": "implement", "behaviors": best["behaviors"], "head_sha": best["sha"],
                    "discarded": discarded,
                    "previous_failed": best["failed"], "best": best,
                    "extra_rounds": state.get("extra_rounds", 0) + extra,
                    "model_tier": tier + 1 if final and tier + 1 < len(rules.MODEL_LADDER) else tier,
                }  # fmt: skip
            case "remediate" if d.rule_id == "FIX-8":  # progreso: otra vuelta con el modelo actual
                return {
                    "next": "implement", "behaviors": behaviors, "previous_failed": failed, "best": best,
                    "extra_rounds": state.get("extra_rounds", 0) + 1,
                }  # fmt: skip
            case "remediate":
                return {"next": "implement", "behaviors": behaviors, "previous_failed": failed, "best": best}
            case "upgrade_model":  # último intento, con un modelo más potente
                return {
                    "next": "implement",
                    "behaviors": behaviors,
                    "previous_failed": failed,
                    "best": best,
                    "model_tier": state.get("model_tier", 0) + 1,
                    "repeated_finding": False,
                }
            case "fix_test" if state.get("test_fixes", 0) < MAX_TEST_FIXES:
                fixes = state.get("test_fixes", 0) + 1
                return {
                    "next": "strategy",
                    "fixing_tests": True,
                    "test_fixes": fixes,
                    "skipped_tests": skipped,
                    # FIX-12 (0.82.0): qué encontró el verificador en cada prueba. Antes el QE corregía a
                    # ciegas (FACT-23: dos correcciones sin tocar el localizador que fallaba).
                    "test_findings": [
                        {"test_id": f.test_id, "causa": f.root_cause_phase, **f.behavior.model_dump()}
                        for f in report.payload.findings
                    ][:20],
                }
            case "fix_test":
                # FIX-11 (0.60.0): el QE ya rehízo sus pruebas MAX_TEST_FIXES veces y el verificador sigue
                # culpando al test (FACT-11: 35 min cada vuelta, sin límite). Decide el Arquitecto con el
                # código: a menudo lo que el test pide es razonable (p. ej. que `npm start` funcione solo).
                why = (f"{MAX_TEST_FIXES} correcciones del QE sin acabar con el fallo",)
                if self._architect_left(state):
                    n = state.get("architect_attempts", 0) + 1
                    self._event("architect_takeover", "orchestrator",
                                rules.Decision("allow", "architect_fix", "FIX-11", why))  # fmt: skip
                    return {
                        "next": "implement", "behaviors": behaviors, "previous_failed": failed, "best": best,
                        "architect_takeover": True, "architect_attempts": n,
                    }  # fmt: skip
                last = "; ".join(f"{f.id}: {f.behavior.model_dump()}" for f in report.payload.findings)[:1500]
                return {"next": "escalate", "best": best, "resume_at": "implement",
                        "escalation_reason": f"FIX-11: {why[0]}. Último fallo: {last}"}  # fmt: skip
            case "escalate" if d.rule_id == "FIX-7" and self._architect_left(state):
                # 0.47.0 (ARCH-1): agotado el Developer, el Arquitecto toma el código en la misma vuelta,
                # con el modelo más potente; el orquestador le da los fallos y decide con sus reglas.
                if to_qe := self._triage(state, report, behaviors):
                    return to_qe
                n = state.get("architect_attempts", 0) + 1
                why = (f"intento {n} de {self.config.architect_attempts} del Arquitecto",)
                arch = rules.Decision("allow", "architect_fix", "ARCH-1", why)
                self._event("architect_takeover", "orchestrator", arch)
                return {
                    "next": "implement", "behaviors": behaviors, "previous_failed": failed, "best": best,
                    "architect_takeover": True, "architect_attempts": n,
                }  # fmt: skip
            case _:
                last = "; ".join(f"{f.id}: {f.behavior.model_dump()}" for f in report.payload.findings)[:1500]
                return {
                    "next": "escalate",
                    "escalation_reason": f"{'; '.join(d.reasons)}. Último fallo: {last}",
                    # La spec, el stack y las pruebas ya valen: la próxima versión sigue en desarrollo.
                    "best": best,
                    "resume_at": "implement" if d.rule_id == "FIX-7" else None,
                }

    def _triage(
        self, state: SliceState, report: QualityEvidenceReport, behaviors: list[dict[str, Any]]
    ) -> SliceState | None:
        """TRIAGE-1 (0.87.0): antes de una ronda del Arquitecto (hasta 1 h), un repaso corto y barato de quién
        tiene la culpa. En FACT-16 el Arquitecto gastó 381 min y el 70 % de los tokens, casi siempre sobre
        código correcto con pruebas del QE mal hechas. Si la culpa es de las pruebas o del entorno, vuelven
        al QE con los fallos; si es del código o no está claro, sigue el Arquitecto."""
        if state.get("test_fixes", 0) >= MAX_TEST_FIXES:
            return None
        prompt = (
            f"# Especificación (solo hechos)\n{self._dump(evaluator_view(self._spec()))}\n\n"
            f"# Fallos\n{self._dump(behaviors)}\n\n"
            f"# Código de las pruebas del QE\n{self.workspace.hidden_sources(40000)}"
        )
        try:
            res = self._call("qe_triage", prompt, cwd=True)
        except AgentError as exc:  # sin repaso se sigue como antes: el Arquitecto
            self._event("triage_failed", "orchestrator", error=str(exc)[:300])
            return None
        assert isinstance(res.output, outputs.BlameOutput)
        o = res.output
        if o.blame not in rules.QE_CAUSES_TRIAGE:
            self._event("triage", "orchestrator", rules.Decision("allow", "architect_fix", "TRIAGE-1",
                                                                 (o.blame, o.reason)))  # fmt: skip
            return None
        self._event(
            "triage", "orchestrator", rules.Decision("deny", "fix_test", "TRIAGE-1", (o.blame, o.reason))
        )
        found = [{"test_id": f.test_id, "causa": o.blame, **f.behavior.model_dump()}
                 for f in report.payload.findings][:20]  # fmt: skip
        return {
            "next": "strategy", "fixing_tests": True, "test_fixes": state.get("test_fixes", 0) + 1,
            "skipped_tests": [], "test_findings": found, "qe_blamed": o.reason,
        }  # fmt: skip

    def _factory_evidence(self, allowed: tuple[str, ...], state: SliceState) -> dict[str, float]:
        """Métricas que mide la fábrica (negocio e integridad), recalculadas desde los contratos."""
        spec, strat = self._spec(), self._strategy()
        report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        sub = self.registry.get_typed(ImplementationSubmission, f"C09-{self.config.item}")
        sub_check = verify_submission(sub, self.workspace.repo, allowed_paths=allowed)
        metrics = factory_metrics(
            evidence=report,
            submission_check=sub_check,
            strategy_check=verify_strategy(strat, spec),
            po_acceptance=state.get("po_accepted"),
        )
        if "app_ratio" in state:  # criterios comprobados contra la app arrancada (caja negra del QE)
            metrics["acceptance_criteria_verified_on_app_ratio"] = state["app_ratio"]
            metrics["item_acceptance_criteria_verified_on_app_ratio"] = state["app_ratio"]
            # GATE-1 (0.37.0): el humo de interfaz es de negocio y lo aporta la fábrica: los criterios que la
            # caja negra del QE no pudo comprobar en la app arrancada.
            total = len(spec.acceptance_criteria())
            metrics["ui_smoke_failures"] = float(round((1 - state["app_ratio"]) * total))
        if self.config.needs_stack and "load_p95_ms" not in self.registry.baseline(self.config.product):
            # GATE-2 (0.37.0): la primera entrega del producto no tiene con qué compararse: no empeora nada.
            metrics["perf_regression_ratio"] = 0.0
        return metrics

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
        if conflicts := self.workspace.integrate("origin/dev", item=self.config.item):
            return self._resolve_conflicts(state, conflicts)
        if (self.workspace.repo / "qa" / "evaluate_gates.py").is_file():
            # GATE-4 (0.38.0): los ficheros de la fábrica en el producto (evaluador, fases, flujos) viajan
            # con cada entrega en su versión vigente; antes solo se escribían al arrancar el producto.
            from factory.product_template import refresh_managed_files

            refresh_managed_files(self.workspace.repo, self.config.product)
        if lesson := state.get("architect_lesson"):  # ARCH-2: solo lo que funcionó se enseña
            add_lesson(self.workspace.repo, self.config.item, lesson)
            self._event("architect_lesson", "orchestrator", file="qa/lecciones-developer.md")
        # La CI del producto evalúa también lo que mide la fábrica (viaja en la rama, firmado).
        evidence = self.workspace.repo / "qa" / "evidence" / f"{self.config.item}.json"
        evidence.parent.mkdir(parents=True, exist_ok=True)
        evidence.write_text(
            json.dumps(self._factory_evidence(self._allowed(state), state), indent=2, sort_keys=True) + "\n"
        )
        head = self.workspace.commit_all(
            role="orchestrator",
            item=self.config.item,
            message=f"{self.config.item}: evidencia de la fábrica",
            session_id="orchestrator",
            model=None,
        )
        if self.config.preflight and self._code_unchanged_since_green():  # PRE-2: ya pasó con este código
            self._event("preflight", "orchestrator", ran=False, failures=[], reused=self.green_sha)
        elif self.config.preflight and self._code_unchanged_since(self.cut_sha):  # PART-1: se cortaría igual
            self._event(
                "preflight", "orchestrator", ran=False, failures=[], skipped="ya se cortó con este código"
            )
        elif self.config.preflight:  # PRE-1: lo que más tumba la CI, antes de abrir la PR
            from factory.control_plane import preflight

            found = (self.preflight_run or preflight.run)(
                self.workspace.repo, self.config.item, **self._mutation_cache()
            )
            self._event("preflight", "orchestrator", ran=found is not None, failures=list(found or ()),
                        **self._skip_reason(found))  # fmt: skip
            self._preflight_runs(found, str(state.get("head_sha") or ""))
            if found:
                pre = DeliveryOutcome(
                    "ci_failed", detail="Prueba previa a la PR (F1–F2) en rojo", failures=found
                )
                return self._after_ci_failure(state, pre, head)
        out = self.pub.deliver(self.config.item, head_sha=head, events=self.registry.events(self.config.item))
        if (
            out.status == "behind"
        ):  # PAR-3 (0.98.0): otra parte entró en dev; se trae dev y se entrega otra vez
            n = state.get("dev_moved", 0) + 1
            self._event("dev_moved", "orchestrator", n=n, pr=out.pr)
            if n > MAX_DEV_MOVED:
                return {
                    "next": "escalate",
                    "escalation_reason": f"PAR-3: dev avanzó {n} veces durante la entrega",
                }
            return self.merge({**state, "dev_moved": n})
        if out.status == "merged":
            self._event("merged", "orchestrator", sha=out.sha, pr=out.pr)
            if self.config.domain and (strat := self._strategy_or_none()):  # DOMAIN-1 (0.137.0)
                covers = sorted({c for tc in strat.payload.test_cases for c in tc.covers})
                self._event("domain_covered", "orchestrator", rule="DOMAIN-1", product=self.config.product,
                            domain=self.config.domain, covers=covers)  # fmt: skip
            if self.config.gdd:  # ZONE-1 (0.135.0): cada cambio integrado cuenta para la confianza de su zona
                clean = not any(
                    r.get("result") == "fail" for r in runs_of(self.registry.events(self.config.item))
                )
                touched = sorted(self._zones(state, head))
                self._event("zone_change", "orchestrator", rule="ZONE-1", zones=touched, clean=clean)
            if out.metrics:
                old = self.registry.baseline(self.config.product)
                self.registry.save_baseline(self.config.product, updated_baseline(old, out.metrics))
            if freeze and freeze.get("fix_item") == self.config.item:
                self.registry.close_freeze(self.config.product, closed_by=self.config.item)
                self._event("line_resumed", "orchestrator", fix_item=self.config.item)
                self._notify("Línea reanudada: el arreglo de rendimiento ya está en dev.")
            self._notify(f"Entregado en dev (preproducción).{f' PR: {out.pr}' if out.pr else ''}")
            return {"status": "merged", "next": "end", "head_sha": head}
        return self._after_ci_failure(state, out, head)

    def _ladder(
        self,
        state: SliceState,
        behaviors: list[dict[str, Any]],
        *,
        source: str,
        key: str,
        reason: str,
        attempt: int | None = None,
    ) -> SliceState:
        """Misma escalera para cualquier fallo que deba arreglar el Developer (QE, CI o PO)."""
        found = sorted(b["input"] for b in behaviors)
        d = rules.remediation_step(
            attempt=state.get("attempt", 1) if attempt is None else attempt,
            max_attempts=self.config.max_attempts,
            model_tier=state.get("model_tier", 0),
            has_design=self.config.has_design,
            root_causes=frozenset(),
            repeated_finding=found == state.get(key),
        )
        common: SliceState = {key: found, "behaviors": behaviors}  # type: ignore[misc]
        moved = state.get("progress_rounds", 0)
        before = state.get(key)
        if d.rule_id == "FIX-7" and before and found != before and moved < MAX_PROGRESS_ROUNDS:
            # PROGRESS-1 (0.173.0, decisión de la persona): el cupo se agotó, pero lo que falla ahora no es lo
            # que fallaba: el intento anterior arregló lo suyo. En FACT-79 cada intento cerraba su fallo (un
            # aviso de estilo, la cobertura, una prueba antigua, una pega del PO) y la parte se bloqueó tres
            # veces igualmente, con su espera cada una. Mientras el fallo sea otro, se sigue (con tope).
            why = (f"el fallo es otro: el anterior se arregló ({moved + 1} de {MAX_PROGRESS_ROUNDS})",)
            go = rules.Decision("deny", "remediate", "PROGRESS-1", why)
            self._event("remediation", "orchestrator", go, source=source)
            return {**common, "next": "implement", "progress_rounds": moved + 1}
        self._event("remediation", "orchestrator", d, source=source)
        if d.action == "remediate":
            return {**common, "next": "implement"}
        if d.action == "upgrade_model":
            return {**common, "next": "implement", "model_tier": state.get("model_tier", 0) + 1}
        if d.rule_id == "FIX-7" and self._architect_left(state):
            # ARCH-1 (0.55.0): también si lo que no se arregla lo dice la CI o el PO, antes de bloquear
            n = state.get("architect_attempts", 0) + 1
            why = (f"{reason}; Arquitecto {n} de {self.config.architect_attempts}",)
            self._event(
                "architect_takeover", "orchestrator", rules.Decision("allow", "architect_fix", "ARCH-1", why)
            )
            return {**common, "next": "implement", "architect_takeover": True, "architect_attempts": n}
        return {**common, "next": "escalate", "escalation_reason": f"{d.rule_id}: {reason}"}

    def _resolve_conflicts(self, state: SliceState, files: list[str]) -> SliceState:
        """SYNC-1 (0.63.0): dev avanzó mientras se hacía el item (FACT-11 tras FACT-14 y 15) y la PR chocaba:
        GitHub no lanza la CI y la entrega esperaba una hora. El Arquitecto resuelve la fusión conservando
        lo de los dos lados; el QE vuelve a verificar el resultado antes de entregar.
        SYNC-2 (0.155.0): FACT-76 chocó tres veces en un día, cada una con otra parte que entró en dev, y la
        tercera se bloqueó sin que nadie lo intentara. El tope es para un mismo choque: si dev avanzó desde
        el último que se resolvió, la cuenta vuelve a empezar."""
        dev = ""
        with contextlib.suppress(Exception):
            dev = self.workspace._git("rev-parse", "MERGE_HEAD")  # noqa: SLF001
        same = bool(dev) and dev == state.get("sync_dev")
        n = (state.get("sync_attempts", 0) if same or not dev else 0) + 1
        why = (f"conflictos con dev en {', '.join(files)}",)
        self._event("dev_conflicts", "orchestrator", rules.Decision("allow", "architect_fix", "SYNC-1", why),
                    files=files, attempt=n)  # fmt: skip
        left = files
        if n <= MAX_SYNC_ATTEMPTS:
            prompt = (
                "Mientras se hacía este item, la rama dev avanzó con otros items y ahora choca con él. "
                "Hay una fusión de origin/dev en curso. Resuelve los marcadores de conflicto "
                "(<<<<<<< ======= >>>>>>>) de estos ficheros conservando el comportamiento de LOS DOS lados: "
                "lo que ya está en dev (otros items aceptados) y lo de este item. No hagas commit, ni "
                "`git merge --abort`, ni cambies otros ficheros salvo lo imprescindible.\n\n"
                f"Ficheros: {files}"
            )
            try:
                self._call("architect_fix", prompt, cwd=True, write_paths=self._allowed(state))
            except AgentError as exc:
                self._event("dev_conflicts_failed", "orchestrator", error=str(exc)[:300])
            left = self.workspace.unresolved(files)
        if left:
            self._git_abort_merge()
            reason = f"SYNC-1: no se pudo resolver el conflicto con dev en {', '.join(left)}"
            # SYNC-3 (0.158.0): QE y PO ya dijeron que sí; al reanudar solo falta integrar dev otra vez.
            best = {"failed": 0, "sha": self.workspace.head(), "behaviors": []}
            return {"next": "escalate", "resume_at": "implement", "best": best, "escalation_reason": reason}
        head = self.workspace.commit_all(
            role="architect", item=self.config.item,
            message=f"{self.config.item}: integra dev (conflictos resueltos)",
            session_id="orchestrator", model=None,
        )  # fmt: skip
        return {"next": "verify", "head_sha": head, "sync_attempts": n, "sync_dev": dev}

    def _git_abort_merge(self) -> None:
        with contextlib.suppress(Exception):
            self.workspace._git("merge", "--abort")  # noqa: SLF001

    def _after_ci_failure(self, state: SliceState, out: DeliveryOutcome, head: str) -> SliceState:
        failures = sorted(out.failures)
        self._event("ci_failed", "orchestrator", pr=out.pr, failures=failures[:50], detail=out.detail)
        if out.status == "blocked" or out.product_problem:
            # RESUME-4 (0.64.0): el código ya pasó al QE y al PO. Se guarda como mejor entrega para que la
            # próxima versión siga desde aquí; antes se borraba y la subtarea empezaba de cero (FACT-11).
            note = Behavior(
                requirement_id="ci", input=out.detail,
                expected="la CI del producto arranca y termina a tiempo",
                actual=f"{out.detail}: si nada cuelga en las pruebas (servidores sin cerrar, esperas "
                       "sin fin), no cambies el código",
            ).model_dump()  # fmt: skip
            best = {"failed": 0, "sha": head, "behaviors": [note]}
            return {"next": "escalate", "head_sha": head, "escalation_reason": out.detail,
                    "resume_at": "implement", "best": best}  # fmt: skip
        perf = [f for f in failures if f.startswith(("trinquete load_", "load_p95_ms", "load_error_rate"))]
        if perf:  # rendimiento peor: se rompe la build, se congela dev y se avisa al Architect
            self.registry.open_freeze(
                self.config.product, rule_id="RATCHET-1", reason="; ".join(perf), fix_item=self.config.item
            )
            self._event("stop_the_line", "orchestrator", reason=perf, fix_item=self.config.item)
            self._event("architect_notified", "orchestrator", reason=perf)
            self._notify(
                f"Parada de línea: el rendimiento empeora ({'; '.join(perf)}). Se avisa al Architect."
            )
        allowed = ", ".join(self._allowed(state))
        behaviors = [
            Behavior(
                requirement_id="quality-gate",
                input=f,
                expected="gate en verde"
                + (
                    ". «Sin evidencia» = falta algo que la fase espera encontrar en el repositorio (mira la "
                    "cabecera de esa fase en «Qué mide cada fase»): créalo tú. Tus ficheros permitidos son: "
                    f"{allowed}. Una disputa no cierra una gate."
                    if "sin evidencia" in f
                    else ""
                ),
                actual=f,
            ).model_dump()
            for f in failures
        ]
        # La CI tiene su propio cupo: lo que solo se ve en la CI llega cuando el Developer ya ha gastado sus
        # intentos con el QE. Cada vuelta de CI le da una ronda nueva de intentos (0.27.0).
        ci_round = state.get("ci_attempt", 0) + 1
        nxt = self._ladder(
            state, behaviors, source="ci", key="previous_ci", reason=out.detail, attempt=ci_round
        )
        fresh: SliceState = {"attempt": 0} if nxt.get("next") == "implement" else {}
        names = [f.removeprefix("trinquete ").split(":")[0].split()[0] for f in failures]
        qe_passed = self._qe_passed()
        if (
            nxt.get("next") == "implement"
            and qe_passed
            and names
            and all(any(q in n for q in QUALITY_ONLY) for n in names)
        ):
            fresh = {**fresh, "quality_only": True}
        if nxt.get("next") == "escalate":  # QE y PO ya dijeron que sí: la próxima versión sigue desde aquí
            fresh = {"resume_at": "implement", "best": {"failed": 0, "sha": head, "behaviors": behaviors}}
        return {"head_sha": head, "ci_attempt": ci_round, **nxt, **fresh}

    # ================================================================== prueba previa temprana (PRE-2)
    def _start_preflight(self, sha: str) -> None:
        """PRE-2 (0.92.0): en FACT-26, 27 y 28 la prueba previa (lint, mutación) se hacía tras aceptar el PO;
        al fallar se repetía la ronda del QE y del PO. Ahora arranca en cuanto el Developer entrega, en
        paralelo con la verificación, sobre ese commit exacto."""
        if not self.config.preflight or sha in self.early or sha == self.green_sha:
            return
        from concurrent.futures import ThreadPoolExecutor

        from factory.control_plane import preflight

        run: Callable[..., tuple[str, ...] | None] = self.preflight_run or preflight.run
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preflight")
        self.early[sha] = pool.submit(
            run, self.workspace.repo, self.config.item, sha=sha, **self._mutation_cache()
        )
        pool.shutdown(wait=False)

    def _mutation_cache(self) -> dict[str, Any]:
        cache = self.config.mutation_cache
        if cache is not None and self.config.mutation_seed is not None:
            with contextlib.suppress(Exception):  # sin ello, la prueba previa sigue como antes
                self.config.mutation_seed()
        return {"cache": cache} if cache is not None else {}

    def _gate_run(self, gate: str, passed: bool, sha: str, judge: str) -> None:
        """GATE-FIG-1 (0.131.0, idea de gdd): una comprobación juzgada, para saber de quién fue cada fallo."""
        self._event("gate_run", "orchestrator", gate=gate, result="pass" if passed else "fail", sha=sha,
                    judge=judge)  # fmt: skip

    def _preflight_runs(self, found: tuple[str, ...] | None, sha: str) -> None:
        """Cada gate de la prueba previa que falla, y las que fallaron antes y ahora pasan. El juez es la
        configuración de calidad del producto (`qa/`) con que se midió."""
        if not self.config.gdd or found is None:
            return
        judge = judge_of(self.workspace.repo / "qa")
        failing = {f.removeprefix("trinquete ").split(":")[0] for f in found}
        before = {r["gate"] for r in runs_of(self.registry.events(self.config.item))
                  if r["gate"].startswith("previa ")}  # fmt: skip
        for gate in sorted(failing | {g.removeprefix("previa ") for g in before}):
            self._gate_run(f"previa {gate}", gate not in failing, sha, judge)

    def _skip_reason(self, found: tuple[str, ...] | None) -> dict[str, Any]:
        """TIME-2 (0.143.0): por qué no se pudo hacer la prueba previa, para que no falle en silencio."""
        from factory.control_plane import preflight

        why = preflight.LAST_SKIP.pop(self.config.item, "") if found is None else ""
        return {"skipped": why} if why else {}

    def _early_failures(self, sha: str | None) -> tuple[str, ...]:
        """Lo que falla en la prueba previa de esta entrega (espera a que acabe); vacío si pasa o no se pudo
        hacer. Se mira una sola vez por entrega."""
        future = self.early.pop(sha or "", None)
        if future is None:
            return ()
        try:
            found = future.result()
        except Exception:  # noqa: BLE001 - si la prueba misma rompe, decide la CI como siempre
            found = None
        self._event("preflight", "orchestrator", ran=found is not None, failures=list(found or ()),
                    early=True, **self._skip_reason(found))  # fmt: skip
        self._preflight_runs(found, str(sha or ""))
        if found == ():
            self.green_sha = str(sha)
        if found is None and sha:  # PART-1: al entregar este mismo código no se espera otra vez el corte
            self.cut_sha = str(sha)
        return tuple(found or ())

    def _new_version_since_blocked(self) -> bool:
        """QUOTA-1 (0.114.0): LIGHT-2 dejó el cupo del QE por parte, para que los desbloqueos de la misma
        versión no lo repusieran (FACT-43: 10 correcciones). Pero tampoco lo reponía una versión nueva:
        FACT-55, con el fallo en las pruebas del QE y el cupo gastado, solo podía ir al Arquitecto, que no
        las toca, y se quedaba bloqueada para siempre. Si desde el último bloqueo hubo un reintento con otra
        versión, el QE vuelve a tener sus correcciones."""
        events = self.registry.events(self.config.item)
        last = max((i for i, e in enumerate(events) if e["kind"] == "escalated"), default=-1)
        return any(e["kind"] == "auto_retry" for e in events[last + 1 :])

    def _qe_passed(self) -> bool:
        """¿La última verificación del QE aprobó la entrega? (LIGHT-3)"""
        try:
            report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        except Exception:  # noqa: BLE001 - sin informe no se sabe: se verifica entera
            return False
        return report.payload.recommendation == "PASS"

    def _code_unchanged_since_green(self) -> bool:
        """¿Desde la entrega que pasó la prueba previa solo cambió la evidencia de la fábrica?"""
        return self._code_unchanged_since(self.green_sha)

    def _code_unchanged_since(self, sha: str) -> bool:
        """¿Desde `sha` solo cambió la evidencia de la fábrica?"""
        if not sha:
            return False
        try:
            self.workspace._git(  # noqa: SLF001
                "diff", "--quiet", sha, "HEAD", "--", ".", ":(exclude)qa/evidence"
            )
        except Exception:  # noqa: BLE001 - hay cambios (o no se puede saber): se repite la prueba
            return False
        return True

    # ================================================================== aceptación a ciegas del PO
    def acceptance(self, state: SliceState) -> SliceState:
        from factory.control_plane.acceptance import app_evidence, verify_acceptance

        head = state.get("head_sha")
        if found := self._early_failures(head):  # PRE-2: el PO no gasta una ronda en código que no entra
            pre = DeliveryOutcome("ci_failed", detail="Prueba previa (F1–F2) en rojo", failures=found)
            return self._after_ci_failure(state, pre, str(head))
        spec, strat = self._spec(), self._strategy()
        report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        evidence = app_evidence(spec, strat, report.payload.test_results, self.workspace.hidden_dir)
        late = {  # SKIP-2 (0.72.0): pruebas aplazadas al paso a pro; sus criterios no los juzga el PO aquí
            t["test_id"]
            for e in self.registry.events(self.config.item)
            if e["kind"] == "deferred_to_release"
            for t in e["data"].get("tests", [])
        } - {t.test_id for t in report.payload.test_results if t.outcome == "passed"}
        # DEFER-2 (0.128.0): en FACT-55 un aplazamiento de una vuelta anterior seguía valiendo cuando sus
        # pruebas ya pasaban: el PO no juzgó ningún criterio (0 % comprobado en la app) y la CI la paró.
        # Lo que ya pasa en la verificación actual no está aplazado.
        deferred = frozenset(
            tc.spec_trace.acceptance_criterion for tc in strat.payload.test_cases if tc.id in late
        )
        evidence = [e for e in evidence if e["criterio"] not in deferred]
        criteria = [
            {"id": ac.id, "criterio": ac.statement, "escenarios": [sc.model_dump() for sc in ac.scenarios]}
            for ac in spec.acceptance_criteria().values()
            if ac.id not in deferred
        ]
        prompt = (
            f"# Fuentes (lo que pidió el negocio)\n{self._dump(self.workspace.sources())}\n\n"
            f"# Criterios de aceptación\n{self._dump(criteria)}\n\n"
            f"# Evidencia de la app (IDs)\n{self._dump(evidence)}"
            + (
                "\n\n# Aplazados al paso a producción (no los juzgues aquí): no se pueden medir en esta "
                f"fase y los comprobará la release\n{self._dump(sorted(deferred))}"
                if deferred
                else ""
            )
            + (
                "\n\n# Tu revisión anterior no se pudo usar: pon en acceptance_criterion SOLO el ID del "
                f"criterio (p. ej. AC-X-1-1) y revisa todos estos\n{self._dump(missed)}"
                if (missed := state.get("acceptance_missed"))
                else ""
            )
        )
        shots_dir = self.workspace.hidden_dir / "visual"
        looks, shots = visual.read(shots_dir)
        if visual.missing(shots_dir):  # VISUAL-2: que no se ejecute nunca pasa en silencio
            gone = rules.Decision("deny", "log", "VISUAL-2", ("la comprobación visual no dio resultado",))
            self._event("exception", "orchestrator", gone)
            self._notify("La comprobación visual no dio resultado: se acepta sin capturas.")
        if looks:
            prompt += ("\n\n# Cómo se ve la app (comprobación automática de la fábrica, VISUAL-1)\n"
                       f"{self._dump(looks)}")  # fmt: skip
        if shots:
            prompt += (
                f"\n\n# Capturas de la app\nEn tu carpeta de trabajo tienes {', '.join(shots)} (el número "
                "es el ancho de la pantalla; sin más nombre es la portada, y con un nombre detrás del ancho "
                "es esa otra página de la app: lo nuevo puede estar en cualquiera de ellas, míralas todas "
                "antes de decir que algo no aparece). Ábrelas con Read y míralas como el negocio: jerarquía, "
                "alineación, espacios, legibilidad y que nada se pise, se repita o quede suelto. Si un "
                "criterio habla del aspecto y la captura no lo cumple, recházalo describiendo lo que ves.\n"
                f"{SIMULATED_DATA}"
            )
        try:
            res = self._call("po_acceptance", prompt, at=shots_dir if shots else None)
        except AgentError as exc:
            return self._agent_failure(state, exc, "acceptance")
        assert isinstance(res.output, outputs.AcceptanceOutput)
        v = verify_acceptance(spec, evidence, res.output, deferred=deferred, shots=shots)
        d = (
            rules.Decision("allow", "merge", "ACCEPT-1")
            if v.accepted
            else rules.Decision("deny", "remediate", "ACCEPT-2", tuple(f"{a}: {o}" for a, o in v.rejected))
        )
        self._event("po_acceptance", "po_acceptance", d, issues=v.issues, app_ratio=v.app_ratio)
        if v.issues:
            self._event(
                "exception", "orchestrator", rules.Decision("deny", "log", "ACCEPT-3", tuple(v.issues))
            )
        if v.accepted and looks and (out := self._visual_rejection(state, looks)):
            return {**out, "po_accepted": False, "app_ratio": v.app_ratio, "acceptance_missed": []}
        off_app = [
            a
            for a in spec.acceptance_criteria()
            if a not in deferred
            and not any(
                e["criterio"] == a and e["en_la_app"] and e["resultado"] == "passed" for e in evidence
            )
        ]
        asked = state.get("app_tests_requests", 0)
        if v.accepted and off_app and asked < APP_TESTS_REQUESTS:
            # ACCEPT-6 (0.141.0): en FACT-67 el PO aceptó 8 criterios, pero uno solo tenía pruebas fuera de la
            # app; la CI exige todos en la app («acceptance_criteria_verified_on_app_ratio» 0.875) y la parte
            # se bloqueó tras gastar Developer y Arquitecto, que no pueden arreglarlo. Antes de entregar, el
            # QE añade esas pruebas, igual que cuando el PO rechaza por eso (ACCEPT-5).
            d6 = rules.Decision("deny", "fix_test", "ACCEPT-6", tuple(off_app))
            self._event("exception", "orchestrator", d6)
            self._notify(f"Sin prueba en la app {', '.join(off_app)}: el QE la añade antes de entregar.")
            return {
                "next": "strategy", "fixing_tests": True, "app_tests_needed": off_app,
                "app_tests_requests": asked + 1, "po_accepted": False, "app_ratio": v.app_ratio,
            }  # fmt: skip
        if v.accepted:
            self._progress(CHECKS_PCT, "el PO acepta: quedan las comprobaciones automáticas")
            return {"next": "merge", "po_accepted": True, "app_ratio": v.app_ratio, "acceptance_missed": []}
        missed = [i.split(":", 1)[0] for i in v.issues if i.endswith("sin revisión del PO")]
        if missed and {a for a, _ in v.rejected} <= set(missed) and not state.get("acceptance_missed"):
            # ACCEPT-4: el PO se dejó criterios sin revisar; es fallo del PO, no del código: lo repite el PO.
            d4 = rules.Decision("deny", "retry", "ACCEPT-4", tuple(missed))
            self._event("exception", "orchestrator", d4)
            return {"next": "acceptance", "acceptance_missed": missed}
        rejected = [a for a, _ in v.rejected if a != "global"]
        untested = [a for a in rejected if not any(e["criterio"] == a and e["en_la_app"] for e in evidence)]
        if rejected and untested == rejected and asked < APP_TESTS_REQUESTS:
            # ACCEPT-5 (0.57.0): el PO rechaza porque nada prueba esos criterios EN LA APP desplegada. No es
            # fallo del código (el Developer no puede arreglarlo): el QE añade pruebas de caja negra.
            d5 = rules.Decision("deny", "fix_test", "ACCEPT-5", tuple(untested))
            self._event("exception", "orchestrator", d5)
            self._notify(f"El PO no ve probados en la app {', '.join(untested)}: el QE añade esas pruebas.")
            return {
                "next": "strategy", "fixing_tests": True, "app_tests_needed": untested,
                "app_tests_requests": asked + 1, "po_accepted": False, "app_ratio": v.app_ratio,
            }  # fmt: skip
        behaviors = [
            Behavior(
                requirement_id=ac, input=obs, expected="aceptado por el PO en la app", actual=obs
            ).model_dump()
            for ac, obs in v.rejected
        ]
        out = self._ladder(state, behaviors, source="po", key="previous_rejections", reason="el PO no acepta")
        if out.get("next") == "escalate":  # el QE ya dijo que sí: la próxima versión sigue desde aquí
            best = {"failed": 0, "sha": state["head_sha"], "behaviors": behaviors}
            out = {**out, "resume_at": "implement", "best": best}
        return {**out, "po_accepted": False, "app_ratio": v.app_ratio, "acceptance_missed": []}

    def _visual_rejection(self, state: SliceState, looks: list[str]) -> SliceState | None:
        """VISUAL-1 (0.85.0): lo que se ve mal vuelve al Developer, pero nunca bloquea la historia ni gasta
        rondas del Arquitecto. Tras MAX_VISUAL_REJECTIONS vueltas solo se apunta y se avisa."""
        done = sum(e["kind"] == "visual_rejected" for e in self.registry.events(self.config.item))
        d = rules.Decision("deny", "remediate", "VISUAL-1", tuple(looks))
        if done < visual.MAX_VISUAL_REJECTIONS:
            behaviors = [
                Behavior(requirement_id="VISUAL-1", input="la portada en un navegador de 375 y 1280 px",
                         expected="nada se sale por la derecha, ningún texto largo se repite y ningún texto "
                                  "se pisa ni se pega con otro", actual=look).model_dump()
                for look in looks
            ]  # fmt: skip
            # Va directo al Developer, fuera de la escalera: lo visual no gasta rondas del Arquitecto
            self._event("visual_rejected", "orchestrator", d)
            return {"next": "implement", "behaviors": behaviors}
        self._event("exception", "orchestrator", rules.Decision("deny", "log", "VISUAL-1", tuple(looks)))
        self._notify("Se entrega aunque la página aún se ve mal en algo: " + "; ".join(looks))
        return None

    def escalate(self, state: SliceState) -> SliceState:
        reason = state.get("escalation_reason") or "sin motivo registrado"
        if arch := state.get("architect_escalation"):  # HELP-2: lo que el Architect pasó al orquestador
            reason = f"{reason} · El Arquitecto escala: {arch}"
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
        return {"status": "escalated", "next": "end"}  # el motivo lo comenta la cola en el ticket

    # ================================================================== grafo
    def build(self, checkpointer: Any = None) -> Any:
        g: Any = StateGraph(SliceState)
        nodes: dict[str, Callable[[SliceState], SliceState]] = {
            "bootstrap": self.bootstrap,
            "harness": self.harness,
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
            "acceptance": self.acceptance,
            "merge": self.merge,
            "escalate": self.escalate,
        }
        for name, fn in nodes.items():
            g.add_node(name, fn)
        # Como en el tablero: Análisis (PO) → Revisión QE → Arquitectura (stack, gates, scripts y pruebas
        # del QE) → Desarrollo → Verificación. El Arquitecto decide con la especificación ya revisada.
        g.add_edge(START, "specify")
        g.add_conditional_edges(
            "bootstrap",
            lambda s: s["next"],
            {"strategy": "strategy", "bootstrap": "bootstrap", "harness": "harness", "escalate": "escalate"},
        )
        g.add_conditional_edges(
            "harness",
            lambda s: s["next"],
            {"strategy": "strategy", "harness": "harness", "escalate": "escalate"},
        )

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
            {
                "bootstrap": "bootstrap",
                "specify": "specify",
                "escalate": "escalate",
            },  # fmt: skip
        )
        g.add_conditional_edges(
            "strategy",
            lambda s: s["next"],
            {"implement": "implement", "strategy": "strategy", "verify": "verify", "escalate": "escalate"},
        )
        g.add_conditional_edges(
            "implement",
            lambda s: s["next"],
            {
                "verify": "verify",
                "implement": "implement",
                "strategy": "strategy",
                "escalate": "escalate",
                "acceptance": "acceptance",
            },  # fmt: skip
        )
        g.add_conditional_edges(
            "verify", lambda s: s["next"], {"gate": "gate", "verify": "verify", "escalate": "escalate"}
        )
        g.add_conditional_edges(
            "gate",
            lambda s: s["next"],
            {
                "merge": "acceptance",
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
        g.add_conditional_edges(
            "acceptance",
            lambda s: s["next"],
            {
                "merge": "merge",
                "implement": "implement",
                "acceptance": "acceptance",
                "strategy": "strategy",
                "escalate": "escalate",
            },  # fmt: skip
        )
        g.add_conditional_edges(
            "merge",
            lambda s: s["next"],
            {"end": END, "implement": "implement", "verify": "verify", "escalate": "escalate"},
        )
        g.add_edge("escalate", END)
        return g.compile(checkpointer=checkpointer)

    def run(self, *, recursion_limit: int = 80, checkpointer: Any = None) -> SliceState:
        """Con `checkpointer`, el avance se guarda paso a paso: si se corta (p. ej. por el cupo de Claude),
        la siguiente llamada sigue en el paso que se cortó, con la rama del item tal como quedó."""
        graph = self.build(checkpointer)
        start: SliceState | None = {
            "item": self.config.item,
            "slice_id": self.config.slice_id,
            "status": "running",
            "flow": FLOW,
            "qe_fix_version": methodology_version(),
        }
        config: dict[str, Any] = {"recursion_limit": recursion_limit}
        if checkpointer is not None:
            thread = f"{self.config.product}:{self.config.item}"
            config["configurable"] = {"thread_id": thread}
            saved = graph.get_state(config)
            if saved.next:
                self.workspace.restore_feature(self.config.item)
                lost = [
                    sha for sha in (saved.values.get("base_sha"), saved.values.get("head_sha"))
                    if sha and not self.workspace.has_commit(sha)
                ]  # fmt: skip
                # Si la historia montó su propio stack y ahora dev ya trae la base común, empieza de nuevo
                # sobre esa base (si no, cada historia tendría su stack y no encajarían al integrarse).
                stale = not self.config.needs_stack and bool(saved.values.get("stack_attempts"))
                # Empezada con otro orden de pasos (antes de 0.26.0 el stack iba antes de la spec y sin
                # GitHub Pages): empieza de nuevo con el orden y las reglas actuales.
                stale = stale or saved.values.get("flow") != FLOW
                if lost or stale:  # o la vuelta anterior se cortó sin guardar la rama
                    self._event("resume_discarded", "orchestrator", missing=lost, base_ready=stale)
                    checkpointer.delete_thread(thread)
                else:
                    self._event("resumed", "orchestrator")
                    start = None
            elif self._resume_in_development(graph, config, saved.values):
                start = None
            else:
                checkpointer.delete_thread(thread)
        final: SliceState = graph.invoke(start, config)
        if checkpointer is not None:
            if final.get("status") == "escalated" and final.get("resume_at") == "implement":
                self.workspace.reset_to(final["best"]["sha"])  # se guarda la mejor entrega, no la última
                self.workspace.save_feature(self.config.item)
            else:
                checkpointer.delete_thread(config["configurable"]["thread_id"])
        return final

    def _design_guide(self) -> str:
        """DESIGN-1 (0.91.0): la guía de diseño adjunta a la petición llega tal cual a quien programa."""
        guides = [text for uri, text in sorted(self.workspace.sources().items()) if is_design_guide(uri)]
        return "".join(f"\n# Guía de diseño de la petición\n{g}\n" for g in guides)

    def _qe_findings(self) -> list[dict[str, Any]]:
        """Hallazgos del último informe del verificador si TODOS son de las pruebas del QE o del entorno."""
        try:
            report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        except Exception:  # noqa: BLE001 - sin informe no hay nada que reanudar con el QE
            return []
        causes = frozenset(f.root_cause_phase for f in report.payload.findings)
        if "test" not in causes or not causes <= rules.QE_CAUSES:
            return []
        return [
            {"test_id": f.test_id, "causa": f.root_cause_phase, **f.behavior.model_dump()}
            for f in report.payload.findings
        ][:20]

    def _diagnosis(self) -> str:
        """DIAG-1 (0.171.0): diagnóstico comprobado de una parte (`diagnoses/<parte>.md`), una vez por texto.
        En FACT-79 el fallo de la prueba se reprodujo en un navegador real, pero la única vía para decírselo
        al QE era que el repaso de culpa (un agente) lo viera por sí mismo, y no lo vio: 80 min más del
        Arquitecto sobre un código correcto. Lo comprobado no se deja a que alguien lo adivine."""
        file = DIAGNOSES / f"{self.config.item}.md"
        if not file.is_file() or not (text := file.read_text(encoding="utf-8").strip()):
            return ""
        mark = hashlib.sha256(text.encode()).hexdigest()[:12]
        if any(e["data"].get("diagnosis") == mark for e in self.registry.events(self.config.item)):
            return ""
        self._event("diagnosis", "orchestrator", diagnosis=mark)
        return text

    def _last_findings(self) -> list[dict[str, Any]]:
        """Los hallazgos del último informe del verificador, sean de quien sean."""
        try:
            report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        except Exception:  # noqa: BLE001 - sin informe, el diagnóstico va solo
            return []
        return [
            {"test_id": f.test_id, "causa": "test", **f.behavior.model_dump()}
            for f in report.payload.findings
        ][:20]

    def _triage_on_resume(self, fresh: SliceState, best: dict[str, Any]) -> SliceState | None:
        """TRIAGE-2 (0.170.0): al reanudar una parte que agotó al Developer se iba derecho al Arquitecto, y el
        repaso de culpa solo llegaba tras otra ronda suya. FACT-79 pasó así cuatro rondas sobre un código
        correcto: la prueba medía la animación antes de tiempo. Con cupo del QE (lo repone una versión nueva),
        el repaso va antes que el Arquitecto."""
        try:
            report = self.registry.get_typed(QualityEvidenceReport, f"C10-{self.config.item}")
        except Exception:  # noqa: BLE001 - sin informe no hay fallos que repasar: sigue el Arquitecto
            return None
        if not report.payload.findings:
            return None
        return self._triage(fresh, report, best.get("behaviors") or [])

    def _resume_in_development(self, graph: Any, config: dict[str, Any], saved: dict[str, Any]) -> bool:
        """RESUME-1: bloqueada por agotar los intentos del Developer, con una versión nueva se sigue en
        desarrollo desde su mejor entrega, con la misma spec, stack y pruebas, y el cupo de intentos nuevo."""
        best = saved.get("best") or {}
        if saved.get("resume_at") != "implement" or saved.get("flow") != FLOW or not best:
            return False
        if not self.config.needs_stack and saved.get("stack_attempts"):  # dev ya trae la base común
            return False
        if not self.workspace.restore_feature(self.config.item) or not all(
            self.workspace.has_commit(sha) for sha in (saved.get("base_sha", ""), best["sha"])
        ):
            return False
        self.workspace.reset_to(best["sha"])
        fresh: SliceState = {
            "status": "running", "next": "implement", "resume_at": None, "repeated_finding": False,
            "submission_problems": [], "head_sha": best["sha"], "behaviors": best["behaviors"],
            "previous_failed": best["failed"], "contracts_hash": saved.get("contracts_hash", ""),
            **RESUME_RESETS,  # type: ignore[typeddict-item]
        }  # fmt: skip
        # 0.47.0 (ARCH-1): si se bloqueó por agotar al Developer, se reanuda directamente con el Arquitecto
        why = str(saved.get("escalation_reason", ""))
        by_developer = "intentos del Developer agotados" in why or why.startswith(("FIX-7", "FIX-11"))
        qe_only = self._qe_findings()
        used = int(saved.get("test_fixes", 0) or 0)
        version = methodology_version()
        # QUOTA-1/QUOTA-2: una versión nueva de la fábrica repone el cupo. QUOTA-2 (0.115.0): en FACT-55 la
        # vuelta vieja desbloqueó la parte y la nueva la tomó sin «reintento»: se compara la versión guardada.
        if self._new_version_since_blocked() or saved.get("qe_fix_version") != version:
            used = 0
        fresh = {**fresh, "test_fixes": used, "quality_only": False, "qe_fix_version": version}
        # EXTRA-1 (0.124.0, decisión de la persona): en FACT-55 la app ya era correcta y solo fallaba la
        # lógica de una prueba del QE, con el arreglo descrito por el verificador; con el cupo gastado iba al
        # Arquitecto, que no toca pruebas, y esperaba a otra versión. Si lo que falla es solo de las pruebas
        # del QE, cada desbloqueo (como mucho MAX_AUTO_UNBLOCKS por versión) le da una corrección más (Opus).
        note = self._diagnosis()
        extra = bool(qe_only) and used >= MAX_TEST_FIXES and not note
        if extra:
            self._event("remediation", "orchestrator", rules.Decision(
                "deny", "fix_test", "EXTRA-1", ("una corrección más del QE al desbloquear",)))  # fmt: skip
        if note:
            # DIAG-1 (0.171.0): hay un diagnóstico comprobado para esta parte: corrige el QE, sin gastar cupo
            fresh = {**fresh, "next": "strategy", "fixing_tests": True, "skipped_tests": [],
                     "test_findings": self._last_findings(), "qe_blamed": DIAGNOSED + note}  # fmt: skip
            self._event("remediation", "orchestrator", rules.Decision(
                "deny", "fix_test", "DIAG-1", ("diagnóstico comprobado: fallo de las pruebas",)))  # fmt: skip
        elif qe_only and (used < MAX_TEST_FIXES or extra):  # LIGHT-2: el cupo del QE es por parte
            # RESUME-4 (0.83.0): si lo último que vio el verificador es solo de las pruebas del QE (o del
            # entorno), se reanuda con el QE y sus hallazgos, no con el Arquitecto (FACT-23: el Arquitecto
            # se reanudaba una y otra vez sobre un código que estaba bien).
            fixes = used if extra else used + 1
            fresh = {**fresh, "next": "strategy", "fixing_tests": True, "test_fixes": fixes,
                     "skipped_tests": [], "test_findings": qe_only}  # fmt: skip
            to_qe = ("se reanuda con el QE: el fallo está en sus pruebas",)
            self._event("remediation", "orchestrator", rules.Decision("deny", "fix_test", "RESUME-4", to_qe))
        elif again := self._triage_on_resume(fresh, best) if by_developer else None:
            fresh = {**fresh, **again}
        elif (by_developer or saved.get("architect_takeover") or qe_only) and self._architect_left(
            saved  # type: ignore[arg-type]
        ):
            fresh = {**fresh, "architect_takeover": True,
                     "architect_attempts": saved.get("architect_attempts", 0) + 1}  # fmt: skip
            self._event("architect_takeover", "orchestrator", rules.Decision(
                "allow", "architect_fix", "ARCH-1", ("se reanuda con el Arquitecto",)))  # fmt: skip
        if why.startswith("SYNC-"):
            # SYNC-3 (0.158.0): FACT-76 se bloqueó al integrar dev con todo aceptado (90 %) y al reanudar
            # empezó de cero (análisis, pruebas, desarrollo). Solo faltaba integrar: se reanuda ahí.
            fresh = {**fresh, "next": "merge", "behaviors": []}
            graph.update_state(config, fresh, as_node="acceptance")
            self._event("resumed", "orchestrator", rule="SYNC-3", at="merge", failed=0)
            return True
        graph.update_state(config, fresh, as_node="remediate")
        self._event("resumed", "orchestrator", rule="RESUME-1", at="implement", failed=best["failed"])
        return True


# Cupos que una versión nueva repone al reanudar (RESUME-1). Puntos 96 y 110 de APRENDIZAJE.md: dos veces se
# olvidó un contador nuevo y la parte reanudada se bloqueó al primer tropiezo. LEARN-2 (0.77.0): una prueba
# exige que todo contador de SliceState esté aquí o, a propósito, en RESUME_KEEPS.
RESUME_RESETS: dict[str, int] = {
    "attempt": 0, "model_tier": 0, "extra_rounds": 0, "ci_attempt": 0, "false_claims": 0,
    "app_tests_requests": 0,  # 0.62.0 (RESUME-3); test_fixes ya no (LIGHT-2): 2 por parte
    "invalid_outputs": 0, "infra_failures": 0,  # 0.76.0 (COUNT-1)
    "sync_attempts": 0, "strategy_attempts": 0,  # 0.77.0 (LEARN-2): los encontró la prueba
    "dev_moved": 0,  # 0.98.0 (PAR-3)
    "progress_rounds": 0,  # 0.173.0 (PROGRESS-1)
}  # fmt: skip
# Se conservan a propósito: fases que no se repiten al reanudar (round, stack_attempts marca que ya hay
# base), la cuenta del Arquitecto (ARCH-1 suma una por reanudación), la versión del flujo y el resultado
# de la verificación anterior (previous_failed se toma de la mejor entrega).
RESUME_KEEPS = frozenset(
    {"round", "stack_attempts", "architect_attempts", "flow", "previous_failed", "test_fixes"}
)

FLOW = 2  # 0.26.0: Análisis → Revisión QE → Arquitectura (con la regla de GitHub Pages) → …

PUBLISH_RULE = (
    "La app se publica SOLO en GitHub Pages, desde la rama dev del repositorio del producto: una web "
    "estática (HTML, CSS y JS), sin servidor propio en producción. Diseña el stack para eso:\n"
    "- Declara en publish_build la orden que construye la web estática y en publish_dir la carpeta con "
    "index.html. La fábrica escribe el flujo de GitHub Actions que la construye y la publica.\n"
    "- Los datos externos (p. ej. el INE) se obtienen al construir, o desde el navegador si el servicio lo "
    "permite (CORS). Nunca hace falta un servidor en producción.\n"
    "- Para las pruebas, compose.yaml sigue arrancando la app en el puerto 8080: sirve esa misma web "
    "estática, construida al arrancar el contenedor para que lea las variables de las dependencias (así "
    "los dobles del QE funcionan).\n"
    "- Las rutas de la web deben ser relativas: Pages la sirve bajo /<repositorio>/."
)

DEPENDENCY_NAME = re.compile(r"[a-z][a-z0-9_]{0,30}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,60}")


def contract_json(c: Contract | BaseModel) -> str:
    return c.model_dump_json(indent=2)


def _closest(mark: str, existing: set[str]) -> str:
    """MARK-HINT-1 (0.150.0): FACT-73 usó «ocupados-detalle» y la app tiene «grafico-ocupados-detalle»; el
    aviso solo decía que era nueva y el QE falló otra vez. Ahora dice cuáles se parecen."""
    import difflib

    near = difflib.get_close_matches(mark, sorted(existing), n=3, cutoff=0.6)
    near += [m for m in sorted(existing) if mark in m and m not in near][: 3 - len(near)]
    return f". ¿Querías decir {', '.join(f'«{m}»' for m in near)}?" if near else ""
