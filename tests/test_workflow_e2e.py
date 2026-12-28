"""Flujo completo con repositorio git real, tests ocultos reales y agentes simulados (sin gastar en IA)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from factory.agents.outputs import (
    BlindDerivationOutput,
    DeveloperOutput,
    HiddenTestFile,
    SpecComparisonOutput,
    StrategyOutput,
    VerifierOutput,
)
from factory.agents.runner import AgentCall, FakeRunner
from factory.contracts.models import (
    Behavior,
    BlindExpectation,
    Comparison,
    EvidenceFinding,
    FileChange,
    RequirementsSpecification,
)
from factory.control_plane.registry import Registry
from factory.control_plane.workflow import Factory, SliceConfig
from factory.demo import po_accepts
from factory.quality import domains
from factory.workspace import GitWorkspace
from tests.conftest import (
    BUGGY_CODE,
    DEV_TEST,
    GOOD_CODE,
    HIDDEN_TESTS,
    SOURCES,
    git,
    spec_payload,
    strategy_payload,
)

BLIND = BlindDerivationOutput(
    expected=[
        BlindExpectation(id="BD-1", statement="suma", quote="la suma de dos enteros"),
        BlindExpectation(id="BD-2", statement="tipos", quote="debe lanzar TypeError"),
    ]
)
MATCH = SpecComparisonOutput(comparison=Comparison(), recommendation="PASS")
STRATEGY = StrategyOutput(
    strategy=strategy_payload(), test_files=[HiddenTestFile(path="test_calc_hidden.py", content=HIDDEN_TESTS)]
)
PASS = VerifierOutput(recommendation="PASS")
FAIL = VerifierOutput(
    recommendation="FAIL",
    findings=[
        EvidenceFinding(
            id="FIND-1",
            test_id="TC-CALC-2",
            severity="high",
            root_cause_phase="implementation",
            behavior=Behavior(
                requirement_id="REQ-CALC-2", input="add(2.5, 1)", expected="TypeError", actual="devuelve 3.5"
            ),
        )
    ],
)


def developer(code: str, *, lie: bool = False) -> Any:
    def write(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        assert "test_calc_hidden" not in call.prompt  # el Developer nunca ve los tests del QE
        (call.cwd / "src" / "calc.py").write_text(code)
        (call.cwd / "tests").mkdir(exist_ok=True)
        (call.cwd / "tests" / "test_calc.py").write_text(DEV_TEST)
        files = [FileChange(path="src/calc.py", change="add")]
        if not lie:
            files.append(FileChange(path="tests/test_calc.py", change="add"))
        return DeveloperOutput(files_changed=files, notes="Confía en mí: está perfecto")

    return write


def build(repo: Path, tmp_path: Path, script: dict[str, list[Any]]) -> tuple[Factory, FakeRunner]:
    runner = FakeRunner(script)
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    return Factory(runner, Registry(), ws, SliceConfig(item="CALC-1")), runner


def base_script() -> dict[str, list[Any]]:
    return {
        "po": [spec_payload()],
        "qe_blind": [BLIND],
        "qe_compare": [MATCH],
        "qe_strategy": [STRATEGY],
        "po_acceptance": [po_accepts] * 3,
    }


def test_happy_path_merges_into_dev(repo: Path, tmp_path: Path) -> None:
    f, runner = build(
        repo, tmp_path, base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    )
    final = f.run()
    assert final["status"] == "merged"
    assert (repo / "src" / "calc.py").read_text() == GOOD_CODE
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "dev"
    # trazabilidad: autor por rol y trailers en el commit del Developer
    log = git(repo, "log", "--topo-order", "--format=%an|%ae|%cn|%B", "-n", "3")
    assert "Factory Developer|developer@factory.local|Factory Orchestrator" in log
    assert "Factory-Role: developer" in log and "Factory-Session:" in log
    assert "Factory-Role: orchestrator" in log
    # el QE no recibió el argumento del PO
    compare_call = next(c for c in runner.calls if c.role == "qe_compare")
    assert "argumento del PO" not in compare_call.prompt
    # la lectura a ciegas ocurrió antes de ver la spec
    roles = [c.role for c in runner.calls]
    assert roles.index("qe_blind") < roles.index("qe_compare")
    kinds = [e["kind"] for e in f.registry.events("CALC-1")]
    assert kinds[-1] == "merged"


def test_failure_then_fix_then_merge(repo: Path, tmp_path: Path) -> None:
    def fix(call: AgentCall) -> DeveloperOutput:
        assert "devuelve 3.5" in call.prompt  # recibe el comportamiento, no el test
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    script = base_script() | {"developer": [developer(BUGGY_CODE), fix], "qe_verifier": [FAIL, PASS]}
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged"
    dev_calls = [c for c in runner.calls if c.role == "developer"]
    assert len(dev_calls) == 2 and dev_calls[0].session_id != dev_calls[1].session_id
    rules_used = [e["rule_id"] for e in f.registry.events("CALC-1") if e["kind"] == "merge_gate"]
    assert rules_used == ["MERGE-4", "MERGE-3"]
    assert "gate_run" not in [e["kind"] for e in f.registry.events("CALC-1")]  # GATE-FIG-1: apagado


def test_lying_developer_is_escalated(repo: Path, tmp_path: Path) -> None:
    liar = developer(GOOD_CODE, lie=True)
    f, _ = build(repo, tmp_path, base_script() | {"developer": [liar, liar, liar]})
    f.config.architect_attempts = 0  # sin el Arquitecto (ARCH-1): se bloquea
    final = f.run()
    assert final["status"] == "escalated"
    exceptions = [e["rule_id"] for e in f.registry.events("CALC-1") if e["kind"] == "exception"]
    assert exceptions == [
        "EX-04",
        "EX-04",
        "EX-03",
    ]  # 2 reintentos y escalado


def test_false_claim_retries_do_not_use_up_the_developer_attempts(repo: Path, tmp_path: Path) -> None:
    """FACT-2: dos entregas mal declaradas gastaban los intentos y el primer fallo de la verificación
    escalaba sin que el Developer lo viera. Ahora el fallo vuelve al Developer."""

    def fix(call: AgentCall) -> DeveloperOutput:
        assert "devuelve 3.5" in call.prompt
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    liar = developer(BUGGY_CODE, lie=True)
    script = base_script() | {
        "developer": [liar, liar, developer(BUGGY_CODE), fix],
        "qe_verifier": [FAIL, PASS],
    }
    f, _ = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    kinds = [e["rule_id"] for e in f.registry.events("CALC-1") if e["kind"] == "remediation"]
    assert kinds and "FIX-7" not in kinds


def test_a_retry_only_has_to_declare_what_the_rejected_attempt_left_out(repo: Path, tmp_path: Path) -> None:
    """CLAIM-3 (0.160.0): en FACT-77 la repetición declaró solo lo suyo y se rechazó por «sin declarar» lo
    que el intento anterior ya había declarado. Lo declarado en entregas rechazadas del tramo cuenta."""

    def rest(call: AgentCall) -> DeveloperOutput:  # declara solo lo que faltaba; calc.py ya se declaró
        assert "false_claim" in call.prompt
        return DeveloperOutput(files_changed=[FileChange(path="tests/test_calc.py", change="add")])

    script = base_script() | {"developer": [developer(GOOD_CODE, lie=True), rest], "qe_verifier": [PASS]}
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert [c.role for c in runner.calls].count("developer") == 2


def test_qe_and_rules_disagree_triggers_second_qe(repo: Path, tmp_path: Path) -> None:
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [FAIL.model_copy(update={"findings": []}), PASS],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged"
    verifier_models = [c.model for c in runner.calls if c.role == "qe_verifier"]
    assert verifier_models == ["claude-opus-5-5", "claude-fable-5-2"]


def test_spec_with_invented_quote_never_reaches_development(repo: Path, tmp_path: Path) -> None:
    bad = spec_payload()
    req = bad.requirements[0].model_copy(
        update={
            "source_ref": bad.requirements[0].source_ref.model_copy(update={"quote": "esto no lo dijo nadie"})
        }
    )
    invented = bad.model_copy(update={"requirements": [req, bad.requirements[1]]})
    script = {
        "po": [invented, invented, invented],
        "qe_blind": [BLIND],
        "qe_compare": [MATCH],
        "qe_strategy": [STRATEGY, STRATEGY],  # aún cita el criterio quitado: no vale
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "escalated"
    assert "developer" not in {c.role for c in runner.calls}
    # SPEC-9: tras la última ronda, lo que no tiene cita literal se quita; el resto lo revisa el QE
    spec = f.registry.get_typed(RequirementsSpecification, "C04-CALC-1")
    assert [r.id for r in spec.payload.requirements] == ["REQ-CALC-2"]
    assert spec.envelope.produced_by.agent == "orchestrator"
    assert any(e["rule_id"] == "SPEC-9" for e in f.registry.events("CALC-1"))


MISSING = SpecComparisonOutput(comparison=Comparison(missing_in_spec=["BD-2: falta"]), recommendation="FAIL")


def test_spec_one_review_one_correction_then_build(repo: Path, tmp_path: Path) -> None:
    script = base_script() | {
        "po": [spec_payload(), spec_payload()],
        "qe_compare": [MISSING],  # una sola revisión, aunque el QE siga sin estar de acuerdo
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, runner = build(repo, tmp_path, script)
    result = f.run()
    assert result["status"] == "merged", result.get("escalation_reason")
    roles = [c.role for c in runner.calls]
    assert roles.count("po") == 2 and roles.count("qe_compare") == 1 and roles.count("qe_blind") == 1
    po_prompts = [c.prompt for c in runner.calls if c.role == "po"]
    assert "BD-2" in po_prompts[1] and "única corrección" in po_prompts[1]
    gate = [e for e in f.registry.events("CALC-1") if e["kind"] == "spec_gate"]
    assert [e["rule_id"] for e in gate] == ["SPEC-4", "SPEC-10"]
    assert "falta:BD-2" in gate[-1]["data"]["reasons"][0]  # queda como aviso


def test_broken_po_correction_falls_back_to_the_last_valid_spec(repo: Path, tmp_path: Path) -> None:
    """FACT-8: la corrección del PO rompió la spec y la historia se bloqueaba (SPEC-9). La spec nunca
    bloquea: se sigue con la última versión válida (SPEC-11)."""
    good = spec_payload()
    reqs = [r.model_copy(update={"source_ref": r.source_ref.model_copy(update={"quote": "inventado"})})
            for r in good.requirements]  # fmt: skip
    broken = good.model_copy(update={"requirements": reqs})
    script = base_script() | {
        "po": [good, broken],
        "qe_compare": [MISSING],
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, _ = build(repo, tmp_path, script)
    result = f.run()
    assert result["status"] == "merged", result.get("escalation_reason")
    spec = f.registry.get_typed(RequirementsSpecification, "C04-CALC-1")
    assert [r.id for r in spec.payload.requirements] == [r.id for r in good.requirements]
    assert any(e["rule_id"] == "SPEC-11" for e in f.registry.events("CALC-1"))


def test_priority_without_valid_quote_is_dropped_not_blocking(repo: Path, tmp_path: Path) -> None:
    from factory.contracts.models import PriorityScores, SourceRef

    bad = PriorityScores(
        business_value=5, urgency=5, risk_reduction=5, effort=5,
        sources=[SourceRef(uri="jira://CALC-1", quote="esto no está en la fuente")],
    )  # fmt: skip
    script = base_script() | {
        "po": [spec_payload(priority=bad)],
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, _ = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    assert f.registry.get_typed(RequirementsSpecification, "C04-CALC-1").payload.priority is None
    assert any(e["kind"] == "priority_dropped" for e in f.registry.events("CALC-1"))


def _strategy_missing_last_case() -> StrategyOutput:
    full = strategy_payload()
    payload = full.model_copy(update={"test_cases": full.test_cases[:-1]})
    return StrategyOutput(strategy=payload, test_files=STRATEGY.test_files)


def test_strategy_retry_gets_the_reasons_and_can_fix_it(repo: Path, tmp_path: Path) -> None:
    script = base_script() | {
        "qe_strategy": [_strategy_missing_last_case(), STRATEGY],
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS],
    }
    f, runner = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in runner.calls if c.role == "qe_strategy"]
    assert "Criterios que debes cubrir" in prompts[0] and "no pasó la verificación" not in prompts[0]
    assert "no pasó la verificación" in prompts[1] and "ac_not_covered" in prompts[1]


def test_strategy_invalid_three_times_says_why_and_retries_with_opus(repo: Path, tmp_path: Path) -> None:
    """RETRY-1 (0.121.0, decisión de la persona): en FACT-55 Sonnet, al corregir, repetía descuidos distintos
    y la parte se bloqueaba tras 2 intentos. Ahora hay 3 y, tras un rechazo, el siguiente lo hace Opus."""
    bad = _strategy_missing_last_case()
    f, runner = build(repo, tmp_path, base_script() | {"qe_strategy": [bad, bad, bad]})
    final = f.run()
    assert final["status"] == "escalated"
    assert "ac_not_covered" in final["escalation_reason"]
    assert [c.role for c in runner.calls].count("qe_strategy") == 3


def test_developer_retry_gets_the_reasons(repo: Path, tmp_path: Path) -> None:
    liar = developer(GOOD_CODE, lie=True)

    def honest(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n")
        # declara todo el intento, también lo que dejó la entrega rechazada en la rama
        return DeveloperOutput(
            files_changed=[
                FileChange(path="src/calc.py", change="add"),
                FileChange(path="tests/test_calc.py", change="add"),
            ]
        )

    script = base_script() | {"developer": [liar, honest], "qe_verifier": [PASS]}
    f, runner = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in runner.calls if c.role == "developer"]
    assert "no pasó la verificación" not in prompts[0] and "no pasó la verificación" in prompts[1]


def test_architect_helps_the_developer_after_each_failure(repo: Path, tmp_path: Path) -> None:
    """HELP-1..3 (0.36.0): tras un fallo, el Architect guía; concede rutas válidas y escala al orquestador."""
    from factory.agents.outputs import ArchitectHelpOutput

    def helper(call: AgentCall) -> ArchitectHelpOutput:
        assert call.cwd is not None and "devuelve 3.5" in call.prompt
        assert "Read" in call.allowed_tools and "Write" not in call.allowed_tools  # solo lectura
        return ArchitectHelpOutput(
            diagnosis="La media usa división entera.",
            instructions=["Usa / en vez de // en src/calc.py"],
            extra_paths=["e2e/*", "qa/*"],
            escalate="la spec no dice cómo redondear",
        )

    def fix(call: AgentCall) -> DeveloperOutput:
        assert "Ayuda del Arquitecto" in call.prompt and "Usa / en vez de //" in call.prompt
        assert "e2e/*" in call.write_allowed_paths and "qa/*" not in call.write_allowed_paths
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    script = base_script() | {
        "developer": [developer(BUGGY_CODE), fix], "qe_verifier": [FAIL, PASS], "architect_help": [helper],
    }  # fmt: skip
    progress: list[tuple[int, str]] = []
    f, runner = build(repo, tmp_path, script)
    f.on_progress = lambda pct, note: progress.append((pct, note))
    assert f.run()["status"] == "merged"
    roles = [c.role for c in runner.calls if c.role in ("developer", "architect_help")]
    assert roles == ["developer", "architect_help", "developer"]  # el primer intento no necesita ayuda
    events = f.registry.events("CALC-1")
    help_event = next(e for e in events if e["kind"] == "architect_help")
    assert help_event["data"]["granted"] == ["e2e/*"] and help_event["data"]["refused"] == ["qa/*"]
    assert any(e["kind"] == "architect_escalation" for e in events)
    assert progress[-1][0] == 90 and progress[0][0] < progress[1][0] < 90  # sube con los requisitos en verde


def test_discarded_delivery_is_explained_so_it_is_not_repeated(repo: Path, tmp_path: Path) -> None:
    """0.45.2 (FACT-10): tras deshacer una entrega que empeora (FIX-9), el Arquitecto y el Developer saben
    que se deshizo; antes el Arquitecto veía que «faltaban» sus cambios y mandaba repetirla."""
    from factory.agents.outputs import ArchitectHelpOutput
    from factory.control_plane.workflow import DISCARDED_NOTE

    worse = "def add(a, b):\n    raise RuntimeError('roto')\n"
    prompts: dict[str, list[str]] = {"architect_help": [], "developer": []}

    def helper(call: AgentCall) -> ArchitectHelpOutput:
        prompts["architect_help"].append(call.prompt)
        return ArchitectHelpOutput(diagnosis="d", instructions=["i"])

    def writes(code: str) -> Any:
        def write(call: AgentCall) -> DeveloperOutput:
            prompts["developer"].append(call.prompt)
            assert call.cwd is not None
            (call.cwd / "src" / "calc.py").write_text(code)
            changed = [FileChange(path="src/calc.py", change="modify")]
            return DeveloperOutput(files_changed=changed, notes=code)

        return write

    script = base_script() | {
        "developer": [developer(BUGGY_CODE), writes(worse), writes(GOOD_CODE)],
        "qe_verifier": [FAIL, FAIL, PASS],
        "architect_help": [helper, helper],
    }
    f, _ = build(repo, tmp_path, script)
    f.config.max_attempts = 5
    assert f.run()["status"] == "merged"
    assert [e["rule_id"] for e in f.registry.events("CALC-1") if e["kind"] == "remediation"][-1] == "FIX-9"
    first, second = prompts["architect_help"]
    assert DISCARDED_NOTE not in first and DISCARDED_NOTE in second and "RuntimeError" in second
    assert DISCARDED_NOTE not in prompts["developer"][0] and DISCARDED_NOTE in prompts["developer"][1]


def test_architect_takes_the_code_when_the_developer_runs_out(repo: Path, tmp_path: Path) -> None:
    """0.47.0 (ARCH-1): agotado el Developer, el Arquitecto programa en la misma vuelta, sin esperar."""
    from factory.agents.outputs import ArchitectHelpOutput

    def fix(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None and "devuelve 3.5" in call.prompt
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    def same_bug(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(BUGGY_CODE + "\n")
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    help_ = ArchitectHelpOutput(diagnosis="d", instructions=["i"])
    script = base_script() | {
        "developer": [developer(BUGGY_CODE), same_bug],  # 0.56.0: 2 intentos del Developer
        "architect_help": [help_],
        "architect_fix": [fix],
        "qe_verifier": [FAIL, FAIL, PASS],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert [c.role for c in runner.calls if c.role in ("developer", "architect_fix")][-1] == "architect_fix"
    assert any(e["rule_id"] == "ARCH-1" for e in f.registry.events("CALC-1"))
    assert "Factory Architect" in git(repo, "log", "--format=%an", "-n", "10")


def test_the_architect_teaches_the_developer_what_it_solved(repo: Path, tmp_path: Path) -> None:
    """0.48.0 (ARCH-2): la lección del Arquitecto se apunta en el producto y llega al Developer después."""
    from factory.agents.outputs import ArchitectFixOutput, ArchitectHelpOutput
    from factory.quality.standards import developer_lessons

    def fix(call: AgentCall) -> ArchitectFixOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return ArchitectFixOutput(
            files_changed=[FileChange(path="src/calc.py", change="modify")],
            lesson="Si el QE ve un dato viejo tras refrescar, léelo de la respuesta del paso de datos.",
        )

    help_ = ArchitectHelpOutput(diagnosis="d", instructions=["i"])
    script = base_script() | {
        "developer": [developer(BUGGY_CODE)],
        "architect_help": [help_],
        "architect_fix": [fix],
        "qe_verifier": [FAIL, PASS],
    }
    f, _ = build(repo, tmp_path, script)
    f.config.max_attempts = 1
    assert f.run()["status"] == "merged"
    taught = developer_lessons(repo)
    assert "## CALC-1" in taught and "léelo de la respuesta del paso de datos" in taught


def test_the_verifier_sees_the_test_code_when_something_fails(repo: Path, tmp_path: Path) -> None:
    """0.49.0 (VER-1): sin el código del test, el verificador no podía decir que el fallo era del test."""
    from tests.conftest import BUGGY_CODE

    script = base_script() | {"developer": [developer(BUGGY_CODE)], "qe_verifier": [FAIL]}
    f, runner = build(repo, tmp_path, script)
    f.config.max_attempts = 1
    f.config.architect_attempts = 0
    f.run()
    prompts = [c.prompt for c in runner.calls if c.role == "qe_verifier"]
    assert "Código de los tests y de sus dobles" in prompts[0]


def test_the_architect_steps_in_when_the_developer_keeps_misdeclaring(repo: Path, tmp_path: Path) -> None:
    """0.51.0 (ARCH-1): agotadas las entregas mal declaradas, entra el Arquitecto antes de bloquear.
    El tipo add/modify mal puesto ya no es una afirmación falsa: lo sabe git."""

    def fix(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        (call.cwd / "tests").mkdir(exist_ok=True)
        (call.cwd / "tests" / "test_calc.py").write_text(DEV_TEST)
        return DeveloperOutput(files_changed=[
            FileChange(path="src/calc.py", change="modify"),  # es nuevo: tipo mal puesto, se acepta
            FileChange(path="tests/test_calc.py", change="add"),
        ])  # fmt: skip

    liar = developer(GOOD_CODE, lie=True)
    script = base_script() | {"developer": [liar, liar, liar], "architect_fix": [fix], "qe_verifier": [PASS]}
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert "architect_fix" in [c.role for c in runner.calls]


def test_po_rejection_for_lack_of_tests_on_the_app_goes_to_the_qe(repo: Path, tmp_path: Path) -> None:
    """0.57.0 (ACCEPT-5): FACT-11 se bloqueó porque nada probaba 3 criterios en la app desplegada; el
    Developer y el Arquitecto no pueden arreglarlo con código: el QE añade pruebas de caja negra."""
    from factory.agents.outputs import AcceptanceOutput

    def reject(call: AgentCall) -> AcceptanceOutput:
        out = po_accepts(call)
        first = out.checks[0].model_copy(update={"verdict": "reject", "observed": "no se ejecutó en la app"})
        return AcceptanceOutput(checks=[first, *out.checks[1:]], verdict="reject")

    native = STRATEGY.model_copy(
        update={"test_files": [f.model_copy(update={"suite": "native"}) for f in STRATEGY.test_files]}
    )
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS, PASS],
        "qe_strategy": [native, STRATEGY],  # la primera, sin pruebas en la app; la segunda, de caja negra
        "po_acceptance": [reject, po_accepts],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert any(e["rule_id"] == "ACCEPT-5" for e in f.registry.events("CALC-1"))
    second = [c for c in runner.calls if c.role == "qe_strategy"][1]
    assert "CONTRA LA APP" in second.prompt
    assert [c.role for c in runner.calls].count("developer") == 1


def test_new_qe_tests_do_not_send_the_code_back_to_an_older_best(repo: Path, tmp_path: Path) -> None:
    """0.58.0 (FIX-10): en FACT-11 la «mejor» entrega (0 fallos) se midió con las pruebas viejas; con las
    nuevas del QE había 5, FIX-9 volvía a ella con los fallos viejos y el Arquitecto no veía los nuevos."""

    from factory.agents.outputs import AcceptanceOutput, ArchitectHelpOutput

    def fixes_both(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None and "no está en caché" in call.prompt  # ve el fallo NUEVO
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\nadd.cached = True\n")
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    def good(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    def reject(call: AgentCall) -> AcceptanceOutput:
        out = po_accepts(call)
        first = out.checks[0].model_copy(update={"verdict": "reject", "observed": "no se ejecutó en la app"})
        return AcceptanceOutput(checks=[first, *out.checks[1:]], verdict="reject")

    stricter = HIDDEN_TESTS.replace("assert add(2, 3) == 5", "assert add(2, 3) == 5 and add.cached").replace(
        "        add(2.5, 1)", "        add(2.5, 1)\n    assert add.cached"
    )
    native = STRATEGY.model_copy(
        update={"test_files": [f.model_copy(update={"suite": "native"}) for f in STRATEGY.test_files]}
    )
    new_tests = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content=stricter)]}
    )
    not_cached = VerifierOutput(
        recommendation="FAIL",
        findings=[
            EvidenceFinding(
                id="FIND-9", test_id="TC-CALC-1", severity="high", root_cause_phase="implementation",
                behavior=Behavior(requirement_id="REQ-CALC-1", input="add(2, 3)", expected="en caché",
                                  actual="no está en caché"),
            )
        ],
    )  # fmt: skip
    script = base_script() | {
        "developer": [developer(BUGGY_CODE), good, fixes_both],
        "architect_help": [ArchitectHelpOutput(diagnosis="d", instructions=["i"])] * 2,
        "qe_verifier": [FAIL, PASS, not_cached, PASS],
        "qe_strategy": [native, new_tests],
        "po_acceptance": [reject, po_accepts],
    }
    f, runner = build(repo, tmp_path, script)
    f.config.max_attempts = 3
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    kinds = [(e["kind"], e.get("rule_id")) for e in f.registry.events("CALC-1")]
    assert ("remediation", "FIX-9") not in kinds and ("best_discarded", None) in kinds


def test_qe_test_fixes_are_capped_then_the_architect_decides(repo: Path, tmp_path: Path) -> None:
    """0.60.0 (FIX-11): en FACT-11 el QE rehacía sus pruebas sin límite (35 min cada vuelta)."""

    test_fault = VerifierOutput(
        recommendation="FAIL",
        findings=[
            EvidenceFinding(
                id="FIND-1", test_id="TC-CALC-1", severity="high", root_cause_phase="test",
                behavior=Behavior(requirement_id="REQ-CALC-1", input="npm start", expected="arranca",
                                  actual="no arranca sin compilar"),
            )
        ],
    )  # fmt: skip

    def arch(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None and "no arranca sin compilar" in call.prompt
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n")
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    script = base_script() | {
        "developer": [developer(BUGGY_CODE)],
        "qe_strategy": [STRATEGY] * 3,  # la primera y 2 correcciones; ni una más
        "qe_verifier": [test_fault, test_fault, test_fault, PASS],
        "architect_fix": [arch],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert [c.role for c in runner.calls].count("qe_strategy") == 3
    assert any(e["rule_id"] == "FIX-11" for e in f.registry.events("CALC-1"))
    # LIGHT-1 (0.108.0): el QE escribe sus pruebas con su modelo y las corrige con Sonnet; QEFIX-1 (0.113.0):
    # la última corrección, otra vez con su modelo
    models = [c.model for c in runner.calls if c.role == "qe_strategy"]
    assert models == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]


def test_dev_moved_and_conflicts_the_architect_merges_and_the_qe_verifies_again(
    repo: Path, tmp_path: Path
) -> None:
    """0.63.0 (SYNC-1): FACT-11 se entregó tras FACT-14 y 15; la PR chocaba con dev y la CI no arrancaba."""
    import subprocess

    def git(*a: str) -> str:
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                              check=True, capture_output=True, text=True).stdout.strip()  # fmt: skip

    here = git("rev-parse", "--abbrev-ref", "HEAD")
    git("checkout", "-q", "-b", "otro-item")
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "calc.py").write_text("def otra() -> int:\n    return 1\n")
    git("add", "-A")
    git("commit", "-q", "-m", "otro item ya en dev")
    git("update-ref", "refs/remotes/origin/dev", "HEAD")
    git("checkout", "-q", here)

    def resolve(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None and "src/calc.py" in call.prompt
        assert "<<<<<<< " in (call.cwd / "src" / "calc.py").read_text()
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n\ndef otra() -> int:\n    return 1\n")
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS, PASS],  # la segunda, sobre el resultado de la fusión
        "architect_fix": [resolve],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert [c.role for c in runner.calls].count("qe_verifier") == 2
    assert "def otra" in (repo / "src" / "calc.py").read_text()
    assert any(e["rule_id"] == "SYNC-1" for e in f.registry.events("CALC-1"))


def test_each_new_clash_with_dev_gets_its_own_attempts(repo: Path, tmp_path: Path) -> None:
    """SYNC-2 (0.155.0): FACT-76 chocó con dev tres veces en un día, cada una por otra parte que acababa de
    entrar, y la tercera se bloqueó sin intentarlo: el tope de dos contaba todos los choques de la parte. El
    tope es para un mismo choque; si dev avanzó, vuelve a empezar."""
    import subprocess

    def git(*a: str) -> str:
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                              check=True, capture_output=True, text=True).stdout.strip()  # fmt: skip

    here = git("rev-parse", "--abbrev-ref", "HEAD")
    (repo / "src").mkdir(exist_ok=True)
    git("checkout", "-q", "-b", "otro-item")
    (repo / "src" / "calc.py").write_text("def otra() -> int:\n    return 1\n")
    git("add", "-A")
    git("commit", "-q", "-m", "otro item ya en dev")
    git("update-ref", "refs/remotes/origin/dev", "HEAD")
    dev = git("rev-parse", "HEAD")
    git("checkout", "-q", here)
    (repo / "src" / "calc.py").write_text(GOOD_CODE)
    git("add", "-A")
    git("commit", "-q", "-m", "este item")

    def resolve(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n\ndef otra() -> int:\n    return 1\n")
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    f, runner = build(repo, tmp_path, base_script() | {"architect_fix": [resolve]})
    conflicts = f.workspace.integrate("origin/dev", item="CALC-1")
    assert conflicts == ["src/calc.py"]
    same = f._resolve_conflicts({"sync_attempts": 2, "sync_dev": dev}, conflicts)  # noqa: SLF001
    assert same["next"] == "escalate" and not [c for c in runner.calls if c.role == "architect_fix"]
    conflicts = f.workspace.integrate("origin/dev", item="CALC-1")
    moved = f._resolve_conflicts({"sync_attempts": 2, "sync_dev": "otro-dev"}, conflicts)  # noqa: SLF001
    assert moved["next"] == "verify", moved.get("escalation_reason")
    assert moved["sync_attempts"] == 1 and moved["sync_dev"] == dev


def test_a_release_fix_for_performance_is_judged_by_the_release_ci(repo: Path, tmp_path: Path) -> None:
    """0.67.0 (REL-3): el arreglo de la memoria de FACT-1 no se podía comprobar en dev (la prueba de
    resistencia solo corre al pasar a pro); el QE pedía escalar sin fin y el código daba vueltas."""
    unsure = VerifierOutput(recommendation="ESCALATE", reasoning="la prueba de resistencia no corre en dev")
    runner = FakeRunner(base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [unsure]})
    reg = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    reg.log_event("CALC-1", "release_failed", {
        "fix_item": "CALC-1-fix1",
        "failures": ["soak_memory_growth_ratio: no alcanza el umbral (valor 0.207, umbral 0.1)"],
    })  # fmt: skip
    final = Factory(runner, reg, ws, SliceConfig(item="CALC-1-fix1")).run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert any(e["rule_id"] == "REL-3" for e in reg.events("CALC-1-fix1"))


def test_a_release_fix_for_something_visible_in_dev_still_needs_the_qe(repo: Path, tmp_path: Path) -> None:
    unsure = VerifierOutput(recommendation="ESCALATE", reasoning="no lo veo claro")
    runner = FakeRunner(
        base_script() | {"developer": [developer(GOOD_CODE)] * 2, "qe_verifier": [unsure] * 2}
    )
    reg = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    reg.log_event("CALC-1", "release_failed", {
        "fix_item": "CALC-1-fix1",
        "failures": ["mutation_score_global: no alcanza el umbral (valor 0.5, umbral 0.8)"],
    })  # fmt: skip
    cfg = SliceConfig(item="CALC-1-fix1", max_attempts=1, architect_attempts=0)
    assert Factory(runner, reg, ws, cfg).run()["status"] == "escalated"
    assert not any(e["rule_id"] == "REL-3" for e in reg.events("CALC-1-fix1"))


def test_a_skipped_qe_test_goes_back_to_the_qe_not_the_developer(repo: Path, tmp_path: Path) -> None:
    """0.71.0 (SKIP-1): en FACT-19 una prueba del QE se omitía y dejaba su requisito sin verificar; volvía
    al Developer, que no ve las pruebas del QE, y tras 2 intentos suyos y 2 del Arquitecto se bloqueó."""
    skipping = HIDDEN_TESTS.replace(
        "def test_tc_calc_2_tipo():", '@pytest.mark.skip(reason="solo en pro")\ndef test_tc_calc_2_tipo():'
    )
    skips = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content=skipping)]}
    )

    def qe_fixes(call: AgentCall) -> StrategyOutput:
        assert "se OMITEN" in call.prompt and "TC-CALC-2" in call.prompt
        return STRATEGY

    escalate = VerifierOutput(recommendation="ESCALATE", reasoning="TC-CALC-2 omitido")
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_strategy": [skips, qe_fixes],
        "qe_verifier": [escalate, PASS],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    roles = [c.role for c in runner.calls]
    assert roles.count("developer") == 1 and roles.count("qe_strategy") == 2
    assert any(e["kind"] == "skipped_tests" for e in f.registry.events("CALC-1"))


def test_a_test_still_skipped_after_the_qe_fixes_is_judged_at_release(repo: Path, tmp_path: Path) -> None:
    """0.72.0 (SKIP-2, decisión de la persona): FACT-19 se bloqueó porque el QE no podía medir «≤ 1,10 × la
    versión anterior» en dev y su prueba seguía omitida tras corregirla 2 veces. Se aplaza al paso a pro."""
    skipping = HIDDEN_TESTS.replace(
        "def test_tc_calc_2_tipo():", '@pytest.mark.skip(reason="sin base B")\ndef test_tc_calc_2_tipo():'
    )
    skips = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content=skipping)]}
    )
    escalate = VerifierOutput(recommendation="ESCALATE", reasoning="TC-CALC-2 omitido")
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_strategy": [skips] * 3,  # la primera y 2 correcciones que siguen omitiendo la prueba
        "qe_verifier": [escalate] * 3,
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    roles = [c.role for c in runner.calls]
    assert roles.count("developer") == 1 and roles.count("qe_strategy") == 3
    deferred = f.registry.events_of_kind("deferred_to_release")
    assert [d["item"] for d in deferred] == ["CALC-1"] and deferred[0]["data"]["tests"][0]["test_id"]


def test_a_qe_suite_that_did_not_run_is_the_qe_s_problem() -> None:
    """0.75.0 (SUITE-1): en FACT-22 la batería de caja negra del QE no llegó a ejecutarse (sin informe) y la
    parte volvía al Developer, que no ve esas pruebas; se bloqueó tras sus intentos y los del Arquitecto."""
    from types import SimpleNamespace

    from factory.contracts.models import TestResult

    def report(*results: TestResult) -> Any:
        return SimpleNamespace(payload=SimpleNamespace(test_results=list(results)))

    not_run = "los tests no llegaron a ejecutarse (sin informe)"
    suite = report(TestResult(test_id="TC-1", outcome="error", detail=not_run),
                   TestResult(test_id="TC-2", outcome="passed"))  # fmt: skip
    assert [t["test_id"] for t in Factory._suite_not_run(suite)] == ["TC-1"]
    app_down = report(
        TestResult(test_id="TC-1", outcome="error", detail="la app no arranca o no pasa su healthcheck")
    )
    assert Factory._suite_not_run(app_down) == []  # la app no arranca: eso sí es del código
    failing = report(TestResult(test_id="TC-1", outcome="error", detail=not_run),
                     TestResult(test_id="TC-2", outcome="failed"))  # fmt: skip
    assert Factory._suite_not_run(failing) == []


def test_a_timeout_and_one_bad_output_are_not_a_repeated_bad_output(repo: Path, tmp_path: Path) -> None:
    """0.76.0 (COUNT-1): en FACT-24 el Developer se cortó por tiempo (infra) y en el reintento dio una salida
    sin formato; los dos fallos sumaron en el mismo contador y la parte se bloqueó por EX-09."""
    from factory.agents.runner import AgentError

    f, _ = build(repo, tmp_path, base_script())
    state: Any = {}
    state |= f._agent_failure(state, AgentError("no respondió en 60 min", kind="infra"), "implement")
    assert state["next"] == "implement"
    state |= f._agent_failure(
        state, AgentError("Sin salida estructurada", kind="invalid_output"), "implement"
    )
    assert state["next"] == "implement"  # primera salida no válida: se repite (EX-08), no se bloquea
    state |= f._agent_failure(
        state, AgentError("Sin salida estructurada", kind="invalid_output"), "implement"
    )
    assert state["next"] == "escalate"  # la segunda sí es repetida (EX-09)


def test_when_the_architect_blames_the_qe_tests_they_go_back_to_the_qe(repo: Path, tmp_path: Path) -> None:
    """0.79.0 (HELP-4): en FACT-22, FACT-23 y FACT-24 el Arquitecto dijo que el fallo estaba en las pruebas
    del QE; solo se anotaba (HELP-2) y el Developer, que no las ve, seguía gastando intentos."""
    from factory.agents.outputs import ArchitectHelpOutput
    from tests.conftest import BUGGY_CODE

    blame = ArchitectHelpOutput(
        diagnosis="El código está bien; la prueba busca la cifra en el sitio equivocado.",
        instructions=["Nada que cambiar en el código"],
        escalate="La detección del conftest del QE mira el nodo equivocado",
        qe_tests_wrong=True,
    )
    f, runner = build(repo, tmp_path, base_script() | {
        "developer": [developer(BUGGY_CODE)], "qe_verifier": [FAIL, PASS],
        "architect_help": [blame], "qe_strategy": [STRATEGY, STRATEGY],
    })  # fmt: skip
    final = f.run()
    roles = [c.role for c in runner.calls]
    assert roles.count("developer") == 1  # no se gastó otro intento del Developer
    fix = [c for c in runner.calls if c.role == "qe_strategy"][1]
    assert "La detección del conftest del QE mira el nodo equivocado" in fix.prompt
    assert "HELP-4" in str(f.registry.events("CALC-1"))
    assert final["status"] != "escalated" or "HELP" not in str(final.get("escalation_reason"))


def test_the_qe_is_told_what_failed_in_its_tests(repo: Path, tmp_path: Path) -> None:
    """0.82.0 (FIX-12): en FACT-23 el QE corregía sus pruebas sin saber qué había fallado; además, la mezcla
    «test» + «environment» iba al Developer (FIX-3)."""
    mixed = VerifierOutput(
        recommendation="FAIL",
        findings=[
            EvidenceFinding(
                id="FIND-1", test_id="TC-CALC-1", severity="high", root_cause_phase="test",
                behavior=Behavior(requirement_id="REQ-CALC-1", input="portada", expected="4 tarjetas",
                                  actual="el localizador solo encuentra 2"),
            ),
            EvidenceFinding(
                id="FIND-2", test_id="TC-CALC-2", severity="high", root_cause_phase="environment",
                behavior=Behavior(requirement_id="REQ-CALC-2", input="git diff", expected="0 cambios",
                                  actual="/work no es un repositorio git"),
            ),
        ],
    )  # fmt: skip
    from tests.conftest import BUGGY_CODE

    script = base_script() | {
        "developer": [developer(BUGGY_CODE), developer(GOOD_CODE)],
        "qe_strategy": [STRATEGY] * 3,
        "qe_verifier": [mixed, PASS, PASS],
    }
    f, runner = build(repo, tmp_path, script)
    f.run()
    roles = [c.role for c in runner.calls]
    first_fix = roles.index("qe_verifier") + 1
    assert roles[first_fix] == "qe_strategy"  # la mezcla «test» + «environment» va al QE, no al Developer
    remediations = [e.get("rule_id") for e in f.registry.events("CALC-1") if e["kind"] == "remediation"]
    assert remediations[0] == "FIX-3"
    fix = [c for c in runner.calls if c.role == "qe_strategy"][1]
    assert "el localizador solo encuentra 2" in fix.prompt and "/work no es un repositorio git" in fix.prompt


def _strategy_with(locator: str, hooks: list[str]) -> StrategyOutput:
    from factory.contracts.models import DeveloperView, TestHook

    payload = strategy_payload().model_copy(update={"developer_view": DeveloperView(
        test_hooks=[TestHook(test_id=h, marks="la tarjeta de la cifra clave") for h in hooks])})  # fmt: skip
    ui = HiddenTestFile(path="test_ui_hidden.py", content=f"def test_tc_calc_9(page):\n    {locator}\n")
    return StrategyOutput(strategy=payload, test_files=[*STRATEGY.test_files, ui])


def test_qe_tests_that_locate_by_internal_details_are_sent_back(repo: Path, tmp_path: Path) -> None:
    """0.84.0 (LOCATE-1): en FACT-16, 7 de 8 bloqueos fueron pruebas que buscaban por clase CSS o por
    posición. Se rechazan antes de ejecutarse, y las marcas que el QE declara llegan al Developer."""
    fragile = _strategy_with('page.locator(".card").count()', [])
    robust = _strategy_with('page.get_by_test_id("cifra-clave")', ["cifra-clave"])
    seen: list[str] = []

    def dev(call: AgentCall) -> DeveloperOutput:
        seen.append(call.prompt)
        return developer(GOOD_CODE)(call)  # type: ignore[no-any-return]

    script = base_script() | {
        "qe_strategy": [fragile, fragile, robust],
        "developer": [dev],
        "qe_verifier": [PASS],
    }
    f, runner = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in runner.calls if c.role == "qe_strategy"]
    assert len(prompts) == 3 and "LOCATE-1" in prompts[1] and "clase CSS" in prompts[1]
    assert "cifra-clave" in seen[0] and "test_ui_hidden" not in seen[0]


def test_marks_the_qe_still_needs_when_fixing_go_to_the_developer(repo: Path, tmp_path: Path) -> None:
    """NEWMARK-1 (0.117.0): en FACT-55 el QE, al corregir, pidió tres veces marcas que la app no tiene y la
    parte se bloqueó («estrategia inválida dos veces»). Si a la segunda solo falla eso, se aceptan sus pruebas
    y el Developer pone las marcas."""
    fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-2", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-2", input="add(2.5, 1)", expected="TypeError",
                              actual="la prueba mira otra página"),
        )],
    )  # fmt: skip
    needs_mark = _strategy_with("assert 'get_by_test_id(\"aviso\")'", ["aviso"])  # sin navegador aquí
    seen: list[str] = []

    def dev(call: AgentCall) -> DeveloperOutput:
        seen.append(call.prompt)
        return _touch_up(0)(call)  # type: ignore[no-any-return]

    script = base_script() | {
        "qe_strategy": [STRATEGY, needs_mark, needs_mark],
        "developer": [developer(BUGGY_CODE), dev],
        "qe_verifier": [fault, PASS, PASS],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert len([c for c in runner.calls if c.role == "qe_strategy"]) == 3
    assert len(seen) == 1 and "aviso" in seen[0]  # el Developer recibe la marca que falta
    # RETRY-1 (0.121.0): la corrección rechazada la repite Opus
    models = [c.model for c in runner.calls if c.role == "qe_strategy"]
    assert models == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
    assert "NEWMARK-1" in str(f.registry.events("CALC-1"))


def test_a_mark_the_qe_uses_without_declaring_it_is_declared_by_the_factory(
    repo: Path, tmp_path: Path
) -> None:
    """MARK-AUTO-1 (0.139.0): en FACT-55 y FACT-62 el QE, al corregir, usó una marca sin declararla en
    developer_view.test_hooks y la estrategia se rechazó hasta bloquear la parte. Ahora la fábrica la declara
    y, como la app no la tiene, el Developer la pone (NEWMARK-1)."""
    fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-2", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-2", input="add(2.5, 1)", expected="TypeError",
                              actual="la prueba mira otra página"),
        )],
    )  # fmt: skip
    undeclared = _strategy_with("assert 'get_by_test_id(\"enlace-contrato\")'", [])
    seen: list[str] = []

    def dev(call: AgentCall) -> DeveloperOutput:
        seen.append(call.prompt)
        return _touch_up(0)(call)  # type: ignore[no-any-return]

    script = base_script() | {
        "qe_strategy": [STRATEGY, undeclared, undeclared],
        "developer": [developer(BUGGY_CODE), dev],
        "qe_verifier": [fault, PASS, PASS],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert len(seen) == 1 and "enlace-contrato" in seen[0]  # el Developer recibe la marca
    events = str(f.registry.events("CALC-1"))
    assert "MARK-AUTO-1" in events and "NEWMARK-1" in events


def test_a_composed_mark_is_declared_as_a_family_for_the_developer(repo: Path, tmp_path: Path) -> None:
    """MARK-FAMILY-1 (0.157.0): FACT-75 se bloqueó porque el QE componía la marca («leyenda-entrada-%s») y la
    estrategia se rechazaba dos veces. La fábrica declara la familia y el Developer la recibe."""
    composed = _strategy_with("assert 'get_by_test_id(\"leyenda-entrada-%s\" % x)'", [])
    seen: list[str] = []

    def dev(call: AgentCall) -> DeveloperOutput:
        seen.append(call.prompt)
        return developer(GOOD_CODE)(call)  # type: ignore[no-any-return]

    script = base_script() | {"qe_strategy": [composed], "developer": [dev], "qe_verifier": [PASS]}
    f, _ = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert "leyenda-entrada-" in seen[0] and "familia de marcas" in seen[0]


def test_qe_tests_that_use_undefined_helpers_are_sent_back(repo: Path, tmp_path: Path) -> None:
    """UNDEF-1 (0.118.0): las pruebas que usan un ayudante que no existe se devuelven al QE antes de
    ejecutarse, con el nombre que falta."""
    extra = HIDDEN_TESTS + "\n\ndef test_tc_calc_1_extra():\n    settle_baseline()\n"
    broken = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content=extra)]}
    )
    script = base_script() | {"qe_strategy": [broken, STRATEGY], "developer": [developer(GOOD_CODE)],
                              "qe_verifier": [PASS]}  # fmt: skip
    f, runner = build(repo, tmp_path, script)
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in runner.calls if c.role == "qe_strategy"]
    assert len(prompts) == 2 and "UNDEF-1" in prompts[1] and "«settle_baseline»" in prompts[1]


def test_a_qe_fix_keeps_coverage_and_may_use_marks_the_app_already_has(repo: Path, tmp_path: Path) -> None:
    """FACT-55 (0.120.0): la corrección del QE se rechazó dos veces porque (COVER-1) dejó un criterio sin
    casos al reescribir la estrategia y (MARKS-2) usaba «tabla-ipc», que la app ya tenía pero no estaba en la
    estrategia anterior. Ahora se conservan los casos de ese criterio y cuentan las marcas del mapa."""
    fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-2", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-2", input="add(2.5, 1)", expected="TypeError",
                              actual="la prueba mira otra página"),
        )],
    )  # fmt: skip
    base = _strategy_with("assert 'get_by_test_id(\"tabla\")'", ["tabla"])
    only_first = base.strategy.model_copy(update={"test_cases": base.strategy.test_cases[:1]})
    fix = base.model_copy(update={"strategy": only_first})  # deja AC-CALC-2-1 sin casos
    script = base_script() | {
        "qe_strategy": [STRATEGY, fix],
        "developer": [developer(BUGGY_CODE)],
        "qe_verifier": [fault, fault, fault],
    }
    f, runner = build(repo, tmp_path, script)
    f._rehearse = lambda *a: []  # type: ignore[method-assign]  # este caso no trata del ensayo (REHEARSE-1)
    pages = f.workspace.hidden_dir / "visual" / "pages.json"
    verify = runner.script["qe_verifier"]

    def verified(call: Any, v: Any) -> Any:
        pages.parent.mkdir(exist_ok=True)
        pages.write_text('[{"page": "/", "title": "Calc", "testids": ["tabla"]}]')  # la app ya la tiene
        return v

    runner.script["qe_verifier"] = [(lambda call, v=v: verified(call, v)) for v in verify]
    f.run()
    qe = [c for c in runner.calls if c.role == "qe_strategy"]
    assert len(qe) >= 2 and "LOCATE-1" not in str(f.registry.events("CALC-1"))
    assert "ac_not_covered" not in str(f.registry.events("CALC-1"))
    assert "COVER-1" in str(f.registry.events("CALC-1"))
    assert [c.role for c in runner.calls].count("qe_verifier") >= 2  # la corrección se verificó


def test_a_qe_fix_sees_the_passing_tests_of_earlier_parts(repo: Path, tmp_path: Path) -> None:
    """PRIOR-1 (0.122.0): en FACT-55 el QE buscaba el aviso de cambios por la palabra «cambio», y su texto
    «de siempre» («Dato revisado…») estaba en las pruebas de FACT-43, que ya pasaron. Al corregir, el QE ve
    las pruebas de partes anteriores que se parecen a lo que falla."""
    fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-2", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-2", input="serie revisada", expected="el aviso",
                              actual="la prueba busca «cambio» y el aviso revisado no lleva esa palabra"),
        )],
    )  # fmt: skip
    for item, content in {
        "OLD-1": "def test_tc_old_1(page):\n    page.get_by_text('Dato revisado: marzo')  # aviso revisado\n",
        "OLD-2": "def test_tc_other(page):\n    page.get_by_text('Pirámide de población')\n",
    }.items():
        (tmp_path / item / "blackbox").mkdir(parents=True)
        (tmp_path / item / "blackbox" / "test_old.py").write_text(content)
    script = base_script() | {
        "developer": [developer(BUGGY_CODE)],
        "qe_strategy": [STRATEGY, STRATEGY, STRATEGY],
        "qe_verifier": [fault] * 3,
    }
    f, runner = build(repo, tmp_path, script)
    f.run()
    fixes = [c.prompt for c in runner.calls if c.role == "qe_strategy"][1:]
    assert fixes and "Dato revisado: marzo" in fixes[0] and "OLD-1/blackbox/test_old.py" in fixes[0]
    assert "Pirámide" not in fixes[0] and "qe-hidden" not in fixes[0].split("Pruebas de partes anteriores")[1]


def _touch_up(n: int, code: str = GOOD_CODE) -> Any:
    """Un arreglo que solo cambia src/calc.py (y lo declara así)."""

    def write(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(code + "\n" * n)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    return write


def test_what_looks_wrong_goes_back_to_the_developer_and_the_po_sees_the_screenshots(
    repo: Path, tmp_path: Path
) -> None:
    """0.85.0 (VISUAL-1): FACT-16 pasó todo y en la web la fuente salía dos veces y los años del eje se
    pisaban en el móvil. La comprobación visual lo devuelve al Developer y el PO ve las capturas."""
    import json

    shots = tmp_path / "qe-hidden" / "visual"
    measured = {"375": {"overflow": 0, "repeated": ["Fuente: Instituto Nacional de Estadística (INE)"],
                        "overlaps": ["«2018» / «2019»"]}, "1280": {"overflow": 0}}  # fmt: skip

    def looks_wrong(call: AgentCall) -> VerifierOutput:
        shots.mkdir(parents=True, exist_ok=True)
        (shots / "visual.json").write_text(json.dumps(measured))
        (shots / "visual-375.png").write_bytes(b"png")
        return PASS

    def looks_fine(call: AgentCall) -> VerifierOutput:
        (shots / "visual.json").write_text(json.dumps({"375": {"overflow": 0}}))
        return PASS

    seen: list[AgentCall] = []

    def po(call: AgentCall) -> Any:
        seen.append(call)
        return po_accepts(call)

    fix = _touch_up(1)
    script = base_script() | {
        "developer": [developer(GOOD_CODE), fix],
        "qe_verifier": [looks_wrong, looks_fine],
        "po_acceptance": [po] * 2,
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    dev = [c.prompt for c in runner.calls if c.role == "developer"]
    assert len(dev) == 2 and "aparece repetido" in dev[1] and "«2018» / «2019»" in dev[1]
    assert "visual-375.png" in seen[0].prompt and seen[0].cwd == shots.resolve()
    assert "datos SIMULADOS" in seen[0].prompt  # SHOTS-1: las cifras de las capturas son inventadas
    assert "VISUAL-1" in str(f.registry.events("CALC-1"))


def test_what_looks_wrong_never_blocks_the_story(repo: Path, tmp_path: Path) -> None:
    """VISUAL-1: tras MAX_VISUAL_REJECTIONS vueltas por lo visual, se entrega y se avisa."""
    import json

    from factory.quality.visual import MAX_VISUAL_REJECTIONS

    shots = tmp_path / "qe-hidden" / "visual"

    def looks_wrong(call: AgentCall) -> VerifierOutput:
        shots.mkdir(parents=True, exist_ok=True)
        (shots / "visual.json").write_text(json.dumps({"375": {"overflow": 40}}))
        return PASS

    n = MAX_VISUAL_REJECTIONS + 1
    devs = [developer(GOOD_CODE), *(_touch_up(i) for i in range(1, n))]
    script = base_script() | {
        "developer": devs,
        "qe_verifier": [looks_wrong] * n,
        "po_acceptance": [po_accepts] * n,
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert sum(c.role == "developer" for c in runner.calls) == n


def _blame(who: str) -> Any:
    from factory.agents.outputs import BlameOutput

    return BlameOutput(blame=who, reason="TC-CALC-2 busca la tarjeta por su clase CSS; la app la muestra")


def test_before_the_architect_a_quick_look_sends_test_faults_to_the_qe(repo: Path, tmp_path: Path) -> None:
    """0.87.0 (TRIAGE-1): en FACT-16 el Arquitecto gastó 381 min sobre código correcto. Antes de su ronda,
    un repaso corto decide de quién es el fallo; si es de las pruebas, vuelven al QE con los fallos."""
    from tests.conftest import BUGGY_CODE

    script = base_script() | {
        "developer": [developer(BUGGY_CODE), _touch_up(1, BUGGY_CODE)],
        "qe_verifier": [FAIL, FAIL, PASS],
        "qe_triage": [_blame("tests")],
        "qe_strategy": [STRATEGY, STRATEGY],
    }
    f, runner = build(repo, tmp_path, script)
    f._rehearse = lambda *a: []  # type: ignore[method-assign]  # este caso no trata del ensayo (REHEARSE-1)
    final = f.run()
    roles = [c.role for c in runner.calls]
    assert "architect_fix" not in roles and roles.count("qe_triage") == 1
    qe = [c.prompt for c in runner.calls if c.role == "qe_strategy"]
    assert len(qe) == 2 and "busca la tarjeta por su clase CSS" in qe[1] and "devuelve 3.5" in qe[1]
    assert "TRIAGE-1" in str(f.registry.events("CALC-1"))
    assert final["status"] != "escalated" or "architect" not in final.get("escalation_reason", "")


def test_when_the_code_is_at_fault_the_architect_still_takes_over(repo: Path, tmp_path: Path) -> None:
    from tests.conftest import BUGGY_CODE

    script = base_script() | {
        "developer": [developer(BUGGY_CODE), _touch_up(1, BUGGY_CODE)],
        "qe_verifier": [FAIL, FAIL],
        "qe_triage": [_blame("code")],
    }
    f, runner = build(repo, tmp_path, script)
    f.run()
    assert "architect_fix" in [c.role for c in runner.calls]


def test_the_developer_receives_the_design_guide_of_the_request(repo: Path, tmp_path: Path) -> None:
    """0.91.0 (DESIGN-1): la paleta y las referencias de la petición llegan a quien programa."""
    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    runner = FakeRunner(script)
    guide = {"jira://CALC-1/adjunto/guia-diseno.md": "Paleta Pantone: Aqua Splash 14-4812"}
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", {**SOURCES, **guide})
    assert Factory(runner, Registry(), ws, SliceConfig(item="CALC-1")).run()["status"] == "merged"
    dev = [c.prompt for c in runner.calls if c.role == "developer"][0]
    assert "# Guía de diseño de la petición" in dev and "Aqua Splash 14-4812" in dev


def test_what_fails_the_pre_pr_check_goes_back_before_the_po_spends_a_round(
    repo: Path, tmp_path: Path
) -> None:
    """0.92.0 (PRE-2): en FACT-26, 27 y 28 la prueba previa (lint, mutación) iba después de que el PO
    aceptara, y al fallar se repetían el QE y el PO. Ahora empieza con cada entrega del Developer, en paralelo
    con el QE, y el PO solo ve código que ya la pasa; al entregar no se repite si el código no cambió."""
    checked: list[str] = []

    def preflight_run(repo_: Path, item: str, sha: str | None = None) -> tuple[str, ...]:
        checked.append(str(sha))
        return ("lint_errors: no alcanza el umbral (valor 4.0, umbral 0.0)",) if len(checked) == 1 else ()

    script = base_script() | {"developer": [developer(GOOD_CODE), _touch_up(1)], "qe_verifier": [PASS, PASS]}
    runner = FakeRunner(script)
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    f = Factory(
        runner, Registry(), ws, SliceConfig(item="CALC-1", preflight=True), preflight_run=preflight_run
    )
    assert f.run()["status"] == "merged"
    roles = [c.role for c in runner.calls]
    assert roles.count("po_acceptance") == 1  # el PO no juzgó la entrega que no pasaba la prueba
    assert roles.index("po_acceptance") > [i for i, r in enumerate(roles) if r == "developer"][1]
    dev_prompts = [c.prompt for c in runner.calls if c.role == "developer"]
    assert "lint_errors" in dev_prompts[1]
    assert len(checked) == 2 and checked[0] != checked[1]  # cada entrega, su commit; al entregar no se repite
    events = [e for e in f.registry.events("CALC-1") if e["kind"] == "preflight"]
    assert [e["data"].get("early") for e in events] == [True, True, None]
    assert events[-1]["data"]["reused"] == checked[1]


def test_a_qe_fix_may_not_touch_a_test_that_already_passed(repo: Path, tmp_path: Path) -> None:
    """KEEP-1 (0.113.0, decisión de la persona): en FACT-55 la primera corrección del QE arregló TC-IPC-1 y la
    segunda lo volvió a romper. KEEP-2 (0.116.0): rechazar la corrección bloqueó FACT-56; ahora la fábrica
    deja tal cual la prueba del caso que ya pasaba y acepta el resto de la corrección."""
    test_fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-2", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-2", input="add(2.5, 1)", expected="TypeError",
                              actual="la prueba no captura bien la excepción"),
        )],
    )  # fmt: skip
    # toca TC-CALC-1, que ya pasaba, y corrige TC-CALC-2 (lo que se le pidió)
    changed = HIDDEN_TESTS.replace("add(2, 3) == 5", "add(3, 2) == 5").replace("add(2.5, 1)", "add(1.5, 1)")
    fix = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content=changed)]}
    )
    script = base_script() | {
        "developer": [developer(BUGGY_CODE)],  # TC-CALC-1 pasa; TC-CALC-2 falla
        "qe_strategy": [STRATEGY, fix, STRATEGY],
        "qe_verifier": [test_fault] * 3,
    }
    f, runner = build(repo, tmp_path, script)
    f._rehearse = lambda *a: []  # type: ignore[method-assign]  # este caso no trata del ensayo (REHEARSE-1)
    hidden = f.workspace.hidden_dir / "blackbox" / "test_calc_hidden.py"
    seen: list[str] = []
    verify = runner.script["qe_verifier"]
    pages = f.workspace.hidden_dir / "visual" / "pages.json"  # MAP-1: lo deja la comprobación de la fábrica

    def verified(call: Any, v: Any) -> Any:
        seen.append(hidden.read_text())
        pages.parent.mkdir(exist_ok=True)
        pages.write_text('[{"page": "/relaciones.html", "title": "Relaciones", "testids": ["grafico-ipc"]}]')
        return v

    runner.script["qe_verifier"] = [(lambda call, v=v: verified(call, v)) for v in verify]
    f.run()
    assert len(seen) >= 2
    after_fix = seen[1]
    assert "add(2, 3) == 5" in after_fix and "add(3, 2)" not in after_fix  # TC-CALC-1, tal cual
    assert "add(1.5, 1)" in after_fix  # el resto de la corrección sí se aplica
    assert "KEEP-2" in str(f.registry.events("CALC-1"))
    fixes = [c.prompt for c in runner.calls if c.role == "qe_strategy"][1:]
    assert fixes and all("/relaciones.html: «Relaciones»" in p for p in fixes)  # MAP-1


def test_a_test_file_the_qe_removed_does_not_come_back(repo: Path, tmp_path: Path) -> None:
    """GONE-1 (0.125.0): en FACT-55 el QE pasó sus casos a otro fichero y KEEP-2 resucitó entero el antiguo,
    con un doble que ya no existía: sus casos fallaron al preparar y gastaron las dos correcciones."""
    test_fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-2", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-2", input="add(2.5, 1)", expected="TypeError",
                              actual="la prueba no captura bien la excepción"),
        )],
    )  # fmt: skip
    moved = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_moved.py", content=HIDDEN_TESTS)]}
    )
    script = base_script() | {
        "developer": [developer(BUGGY_CODE)],  # TC-CALC-1 pasa; TC-CALC-2 falla
        "qe_strategy": [STRATEGY, moved, moved],
        "qe_verifier": [test_fault] * 3,
    }
    f, runner = build(repo, tmp_path, script)
    blackbox = f.workspace.hidden_dir / "blackbox"
    seen: list[list[str]] = []
    verify = runner.script["qe_verifier"]

    def verified(call: Any, v: Any) -> Any:
        seen.append(sorted(p.name for p in blackbox.rglob("*.py")))
        return v

    runner.script["qe_verifier"] = [(lambda call, v=v: verified(call, v)) for v in verify]
    f.run()
    assert len(seen) >= 2 and seen[0] == ["test_calc_hidden.py"]
    assert seen[1] == ["test_calc_moved.py"]  # el fichero que el QE quitó no vuelve


def test_a_qe_fix_keeps_the_app_configuration_it_already_had(repo: Path, tmp_path: Path) -> None:
    """KEEP-3 (0.126.0, decisión de la persona): en FACT-55 una corrección del QE quitó `app.env.json`, que
    bajaba la caché de la app de 1 hora a 3 segundos, y sus pruebas nunca veían los datos nuevos."""
    test_fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-2", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-2", input="add(2.5, 1)", expected="TypeError",
                              actual="la prueba no captura bien la excepción"),
        )],
    )  # fmt: skip
    env = HiddenTestFile(path="app.env.json", content='{"CACHE_TTL_SECONDS": "3"}')
    with_env = STRATEGY.model_copy(update={"test_files": [*STRATEGY.test_files, env]})
    script = base_script() | {
        "developer": [developer(BUGGY_CODE)],
        "qe_strategy": [with_env, STRATEGY, STRATEGY],  # la corrección ya no trae la configuración
        "qe_verifier": [test_fault] * 3,
    }
    f, runner = build(repo, tmp_path, script)
    conf = f.workspace.hidden_dir / "blackbox" / "app.env.json"
    seen: list[bool] = []
    verify = runner.script["qe_verifier"]

    def verified(call: Any, v: Any) -> Any:
        seen.append(conf.is_file() and "CACHE_TTL_SECONDS" in conf.read_text())
        return v

    runner.script["qe_verifier"] = [(lambda call, v=v: verified(call, v)) for v in verify]
    f.run()
    assert len(seen) >= 2 and all(seen)
    assert "KEEP-3" in str(f.registry.events("CALC-1"))


def test_a_qe_fix_is_rehearsed_against_the_app_before_the_verifier(repo: Path, tmp_path: Path) -> None:
    """REHEARSE-1 (0.130.0, decisión de la persona): en FACT-55 y FACT-58 cada corrección del QE arreglaba
    un fallo de lógica de su prueba y metía otro, y cada vuelta pasaba por el verificador. Ahora la
    corrección se ensaya contra la app antes: el QE ve lo que falla y lo arregla sin otra verificación."""
    test_fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-1", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-1", input="add(2, 3)", expected="5",
                              actual="la prueba espera 6: el fallo está en la prueba"),
        )],
    )  # fmt: skip
    broken = HIDDEN_TESTS.replace("add(2, 3) == 5", "add(2, 3) == 6")
    wrong = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content=broken)]}
    )
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_strategy": [wrong, wrong, STRATEGY],  # la primera corrección sigue mal; el ensayo lo ve
        "qe_verifier": [test_fault, PASS],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    roles = [c.role for c in runner.calls]
    assert roles.count("qe_strategy") == 3 and roles.count("qe_verifier") == 2
    fixes = [c.prompt for c in runner.calls if c.role == "qe_strategy"]
    assert "REHEARSE-1" in fixes[2] and "TC-CALC-1" in fixes[2]
    assert "REHEARSE-1" in str(f.registry.events("CALC-1"))


def test_a_style_only_fix_does_not_repeat_the_black_box_verification(repo: Path, tmp_path: Path) -> None:
    """LIGHT-3 (0.108.0, decisión de la persona): en FACT-43 cada arreglo de estilo, cobertura o mutación
    repetía la verificación de caja negra (~15 min por vuelta) sobre una entrega que el QE ya había aprobado.
    Ahora solo se repite la prueba previa; lo que hace la app lo comprueba la CI al integrar. Si lo que falla
    mide la app (aquí, las pruebas de humo), sí se verifica otra vez."""

    def run(failure: str, protected: tuple[str, ...] = ()) -> tuple[list[str], Any]:
        checked: list[str] = []

        def preflight_run(repo_: Path, item: str, sha: str | None = None) -> tuple[str, ...]:
            checked.append(str(sha))
            return (failure,) if len(checked) == 1 else ()

        script = base_script() | {
            "developer": [developer(GOOD_CODE), _touch_up(1)],
            "qe_verifier": [PASS] * 2,
        }
        runner = FakeRunner(script)
        ws = GitWorkspace(repo, tmp_path / f"qe-hidden-{len(failure)}", SOURCES)
        config = SliceConfig(item="CALC-1", preflight=True, gdd=bool(protected), protected=protected)
        f = Factory(runner, Registry(), ws, config, preflight_run=preflight_run)
        final = f.run()
        assert final["status"] == "merged", final.get("escalation_reason")
        return [c.role for c in runner.calls], f

    mutation = "trinquete mutation_score_global: 0.98 (ref. 1.0) — arregla en concreto: src/calc.py:3"
    roles, f = run(mutation)
    assert roles.count("qe_verifier") == 1 and roles.count("po_acceptance") == 1
    assert any(e["kind"] == "quality_only_fix" for e in f.registry.events("CALC-1"))


def test_in_the_protected_zone_a_style_fix_is_verified_again(repo: Path, tmp_path: Path) -> None:
    """ZONE-1 (0.135.0, idea de gdd): en la zona protegida que declara la persona no hay atajo (LIGHT-3).
    Cada cambio integrado deja sus zonas y si fue limpio, para la confianza de cada zona."""

    def run(failure: str, protected: tuple[str, ...] = ()) -> tuple[list[str], Any]:
        checked: list[str] = []

        def preflight_run(repo_: Path, item: str, sha: str | None = None) -> tuple[str, ...]:
            checked.append(str(sha))
            return (failure,) if len(checked) == 1 else ()

        script = base_script() | {
            "developer": [developer(GOOD_CODE), _touch_up(1)],
            "qe_verifier": [PASS] * 2,
        }
        runner = FakeRunner(script)
        ws = GitWorkspace(repo, tmp_path / f"qe-hidden-{len(failure)}", SOURCES)
        config = SliceConfig(item="CALC-1", preflight=True, gdd=bool(protected), protected=protected)
        f = Factory(runner, Registry(), ws, config, preflight_run=preflight_run)
        final = f.run()
        assert final["status"] == "merged", final.get("escalation_reason")
        return [c.role for c in runner.calls], f

    mutation = "trinquete mutation_score_global: 0.98 (ref. 1.0) — arregla en concreto: src/calc.py:3"
    roles, f = run(mutation, protected=("src/*",))
    assert roles.count("qe_verifier") == 2
    assert "zone_protected" in [e["kind"] for e in f.registry.events("CALC-1")]
    change = next(e["data"] for e in f.registry.events("CALC-1") if e["kind"] == "zone_change")
    assert "protegida" in change["zones"] and not change["clean"]  # la prueba previa falló una vez


def test_a_failure_the_app_shows_is_verified_again(repo: Path, tmp_path: Path) -> None:
    """LIGHT-3: solo se salta la caja negra si lo que falla es estilo, cobertura o mutación."""
    checked: list[str] = []

    def preflight_run(repo_: Path, item: str, sha: str | None = None) -> tuple[str, ...]:
        checked.append(str(sha))
        return ("ui_smoke_failures: no alcanza el umbral (valor 1, umbral 0)",) if len(checked) == 1 else ()

    script = base_script() | {"developer": [developer(GOOD_CODE), _touch_up(1)], "qe_verifier": [PASS] * 2}
    runner = FakeRunner(script)
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    f = Factory(
        runner, Registry(), ws, SliceConfig(item="CALC-1", preflight=True), preflight_run=preflight_run
    )
    assert f.run()["status"] == "merged"
    assert [c.role for c in runner.calls].count("qe_verifier") == 2


def test_a_deferral_from_an_earlier_round_ends_when_its_tests_pass(repo: Path, tmp_path: Path) -> None:
    """DEFER-2 (0.128.0): en FACT-55 un aplazamiento a pro de una vuelta anterior seguía valiendo cuando sus
    pruebas ya pasaban: el PO no juzgó ningún criterio (0 % comprobado en la app) y la CI la paró."""
    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    f, runner = build(repo, tmp_path, script)
    f.registry.log_event("CALC-1", "deferred_to_release", {
        "role": "orchestrator", "tests": [{"test_id": "TC-CALC-1"}, {"test_id": "TC-CALC-2"}]})  # fmt: skip
    assert f.run()["status"] == "merged"
    po = [c.prompt for c in runner.calls if c.role == "po_acceptance"]
    assert po and "los comprobará la release" not in po[-1]
    accepted = [e["data"] for e in f.registry.events("CALC-1") if e["kind"] == "po_acceptance"]
    assert accepted and accepted[-1]["app_ratio"] > 0


def test_with_gdd_on_each_judged_check_is_logged_and_blamed(repo: Path, tmp_path: Path) -> None:
    """GATE-FIG-1 (0.131.0, idea de gdd): con las medidas activadas, cada requisito juzgado deja su código y
    su juez, y las cifras dicen de quién fue cada fallo. Apagadas (por defecto), no se apunta nada."""
    from factory.cli import delivery_figures

    def fix(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    def flow(gdd: bool) -> Any:
        script = base_script() | {"developer": [developer(BUGGY_CODE), fix], "qe_verifier": [FAIL, PASS]}
        f, _ = build(repo, tmp_path / str(gdd), script)
        f.config.gdd = gdd
        final = f.run()
        assert final["status"] == "merged", final.get("escalation_reason")
        return f

    assert not SliceConfig(item="X").gdd  # apagadas por defecto
    on = flow(True)
    figs = delivery_figures(on.registry, "CALC-1")["comprobaciones"]
    assert figs["QE REQ-CALC-2"]["por_causa"] == {"producto": 1}  # lo arregló el código
    assert figs["QE REQ-CALC-1"]["fallos"] == 0


def test_the_third_time_the_same_check_fails_the_next_try_gets_a_relay(repo: Path, tmp_path: Path) -> None:
    """REPEAT-1 (0.132.0, idea de gdd): a la tercera vez que falla la misma comprobación, el siguiente intento
    lleva un relevo corto (qué falla otra vez y qué se intentó) y sube un nivel de modelo."""
    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    f, runner = build(repo, tmp_path, script)
    f.config.gdd = True
    for sha in "abc":
        f.registry.log_event("CALC-1", "gate_run", {"gate": "QE REQ-CALC-2", "result": "fail", "sha": sha})
    assert f.run()["status"] == "merged"
    dev = next(c for c in runner.calls if c.role == "developer")
    assert "Relevo: obstáculo repetido" in dev.prompt and "QE REQ-CALC-2" in dev.prompt
    assert dev.model == "claude-opus-5-5"  # el Developer va con Sonnet: sube un nivel
    assert "REPEAT-1" in str(f.registry.events("CALC-1"))


def test_a_new_qe_test_must_fail_against_the_app_without_the_change(repo: Path, tmp_path: Path) -> None:
    """PROVE-1 (0.133.0, idea de gdd «probar la puerta antes de fiarse»): antes de que el Developer empiece,
    cada prueba nueva del QE debe fallar contra la app sin el cambio; si pasa, no prueba nada y vuelve al QE.
    Las marcadas `preserves` (lo que ya funcionaba) deben pasar."""
    hollow = (  # TC-CALC-1 pasa sin el cambio: no prueba nada
        "import pytest\n\n\ndef test_tc_calc_1_suma():\n    assert True\n\n\n"
        "def test_tc_calc_2_tipo():\n    from calc import add\n\n    with pytest.raises(TypeError):\n"
        "        add(2.5, 1)\n"
    )
    empty = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content=hollow)]}
    )
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_strategy": [empty, STRATEGY],
        "qe_verifier": [PASS],
    }
    f, runner = build(repo, tmp_path, script)
    f.config.gdd = True
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in runner.calls if c.role == "qe_strategy"]
    assert len(prompts) == 2 and "PROVE-1 TC-CALC-1: pasa contra la app SIN el cambio" in prompts[1]
    assert "TC-CALC-2" not in prompts[1].split("PROVE-1")[-1].split("\n")[0]


def test_the_qe_must_cover_the_tests_the_product_domain_requires(repo: Path, tmp_path: Path) -> None:
    """DOMAIN-1 (0.136.0, decisión de la persona): el dominio de negocio del producto añade pruebas
    obligatorias. La estrategia que no las cubre vuelve al QE diciendo cuáles faltan."""
    must = list(domains.required("datos_publicos"))
    base = strategy_payload()
    first = base.test_cases[0].model_copy(update={"covers": must})
    full = STRATEGY.model_copy(
        update={"strategy": base.model_copy(update={"test_cases": [first, *base.test_cases[1:]]})}
    )
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_strategy": [STRATEGY, full],
        "qe_verifier": [PASS],
    }
    f, runner = build(repo, tmp_path, script)
    f.config.domain = "datos_publicos"
    assert f.run()["status"] == "merged"
    prompts = [c.prompt for c in runner.calls if c.role == "qe_strategy"]
    assert len(prompts) == 2 and "`source_fidelity`" in prompts[0]
    assert "DOMAIN-1 falta la prueba obligatoria `provenance`" in prompts[1]
    # 0.137.0 (decisión de la persona): una vez por producto; la parte siguiente ya no las pide
    covered = [e["data"] for e in f.registry.events("CALC-1") if e["kind"] == "domain_covered"]
    assert covered and set(covered[0]["covers"]) == set(must)
    f.config.item = "CALC-2"
    assert domains.uncovered("datos_publicos", f._domain_done()) == {}


def test_an_acceptance_without_tests_on_the_app_gets_them_before_delivery(repo: Path, tmp_path: Path) -> None:
    """ACCEPT-6 (0.141.0): en FACT-67 el PO aceptó criterios que solo tenían pruebas fuera de la app; la CI
    exige todos comprobados en la app y la parte se bloqueó tras gastar Developer y Arquitecto. Antes de
    entregar, el QE añade esas pruebas de caja negra."""
    native = STRATEGY.model_copy(
        update={"test_files": [f.model_copy(update={"suite": "native"}) for f in STRATEGY.test_files]}
    )
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_verifier": [PASS, PASS],
        "qe_strategy": [native, STRATEGY],
        "po_acceptance": [po_accepts, po_accepts],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert any(e["rule_id"] == "ACCEPT-6" for e in f.registry.events("CALC-1"))
    second = [c for c in runner.calls if c.role == "qe_strategy"][1]
    assert "CONTRA LA APP" in second.prompt
    assert [c.role for c in runner.calls].count("developer") == 1
    assert final.get("app_ratio") == 1.0


def test_tests_that_never_ran_are_not_deferred_to_release(repo: Path, tmp_path: Path) -> None:
    """DEFER-1 (0.123.0): en FACT-55 el ejecutor no recogió el fichero de pruebas del QE (ninguna se ejecutó)
    y SKIP-2, con el cupo de correcciones gastado, lo aplazó todo a pro: la parte se integró con 0 requisitos
    verificados y la CI la paró. Lo que no llegó a ejecutarse vuelve al QE; nunca se aplaza."""
    unrun = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content="import pytest\n")]}
    )
    escalate = VerifierOutput(recommendation="ESCALATE", reasoning="ninguna prueba aparece en los resultados")
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_strategy": [unrun, STRATEGY],
        "qe_verifier": [escalate, PASS],
        "qe_verifier_2": [escalate],
    }
    f, runner = build(repo, tmp_path, script)
    for _ in range(2):  # el cupo de correcciones de pruebas omitidas ya se gastó (SKIP-2 podría aplazar)
        f.registry.log_event("CALC-1", "skipped_tests", {"role": "orchestrator"})
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert "deferred_to_release" not in [e["kind"] for e in f.registry.events("CALC-1")]
    assert [c.role for c in runner.calls].count("qe_strategy") == 2


def test_a_qe_test_that_never_ran_goes_back_to_the_qe_not_the_developer(repo: Path, tmp_path: Path) -> None:
    """0.101.0 (RUN-1): en FACT-40 la prueba TC-REGR-1 (un `.spec.ts` que la suite no recoge) no salió en
    los resultados, ni pasada ni fallada. Su requisito quedó sin verificar, el segundo QE pidió escalar y la
    parte volvió al Developer hasta agotar sus intentos. El Developer no ve esa prueba: la arregla el QE."""
    lost = HIDDEN_TESTS.split("def test_tc_calc_2_tipo")[0]  # TC-CALC-2 declarada, pero no se ejecuta
    unrun = STRATEGY.model_copy(
        update={"test_files": [HiddenTestFile(path="test_calc_hidden.py", content=lost)]}
    )
    seen: list[str] = []

    def qe_fixes(call: AgentCall) -> StrategyOutput:
        seen.append(call.prompt)
        return STRATEGY

    escalate = VerifierOutput(recommendation="ESCALATE", reasoning="TC-CALC-2 no aparece en los resultados")
    script = base_script() | {
        "developer": [developer(GOOD_CODE)],
        "qe_strategy": [unrun, qe_fixes],
        "qe_verifier": [escalate, PASS],
        "qe_verifier_2": [escalate],
    }
    f, runner = build(repo, tmp_path, script)
    final = f.run()
    assert final["status"] == "merged", final.get("escalation_reason")
    assert [c.role for c in runner.calls].count("developer") == 1
    assert "NO SE EJECUTARON" in seen[0] and "TC-CALC-2" in seen[0]


def test_a_preflight_cut_short_is_not_waited_for_again_at_delivery(repo: Path, tmp_path: Path) -> None:
    """PART-1 (0.145.0): en la nube, la prueba previa de FACT-64, 65, 69 y 70 se cortó 11 veces en la
    mutación. Al entregar se lanzaba otra vez sobre el mismo código y la entrega esperaba otros 45 min para
    cortarse igual. Si ya se cortó con este código, decide la CI sin esperar."""
    checked: list[str] = []

    def preflight_run(repo_: Path, item: str, sha: str | None = None) -> tuple[str, ...] | None:
        checked.append(str(sha))
        return None

    script = base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]}
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    f = Factory(FakeRunner(script), Registry(), ws, SliceConfig(item="CALC-1", preflight=True),
                preflight_run=preflight_run)  # fmt: skip
    assert f.run()["status"] == "merged"
    assert len(checked) == 1
    events = [e for e in f.registry.events("CALC-1") if e["kind"] == "preflight"]
    assert events[-1]["data"]["skipped"] == "ya se cortó con este código"


def test_a_new_mark_while_fixing_tests_names_the_existing_ones_that_look_alike() -> None:
    """MARK-HINT-1 (0.150.0): FACT-73 se bloqueó porque el QE usó «ocupados-detalle» y la app tiene
    «grafico-ocupados-detalle». El aviso solo decía que era nueva; ahora dice cuáles se parecen."""
    from factory.control_plane.workflow import _closest

    existing = {"grafico-ocupados-detalle", "grafico-ocupados-detalle-trimestre", "tabla-ipc"}
    assert "«grafico-ocupados-detalle»" in _closest("ocupados-detalle", existing)
    assert "tabla-ipc" not in _closest("ocupados-detalle", existing)
    assert _closest("nada-que-ver", {"tabla-ipc"}) == ""


def test_a_different_failure_each_time_is_progress_not_a_block(repo: Path, tmp_path: Path) -> None:
    """PROGRESS-1 (0.173.0, decisión de la persona): en FACT-79 cada intento arreglaba lo que se le pedía y
    aparecía una pega distinta (un aviso de estilo, la cobertura, una prueba antigua, el PO); a los dos
    intentos se bloqueaba igualmente, tres veces en una tarde. Con el cupo agotado, si lo que falla ahora es
    otra cosa se sigue; si es lo mismo, o ya van MAX_PROGRESS_ROUNDS vueltas de más, se escala como antes."""
    from factory.control_plane.workflow import MAX_PROGRESS_ROUNDS

    f, _ = build(repo, tmp_path, base_script())
    now = [{"input": "la tabla no se lee a 375 px"}]
    spent = {"attempt": 99, "previous_ci": ["src/a.test.ts:51 sonarjs/void-use"]}

    def step(state: dict[str, Any]) -> dict[str, Any]:
        return dict(f._ladder(state, now, source="ci", key="previous_ci", reason="CI en rojo"))  # type: ignore[arg-type]

    went_on = step(spent)
    assert went_on["next"] == "implement" and went_on["progress_rounds"] == 1
    assert "PROGRESS-1" in str(f.registry.events("CALC-1"))
    same = step({**spent, "previous_ci": ["la tabla no se lee a 375 px"]})
    assert "progress_rounds" not in same  # el mismo fallo otra vez no es progreso
    capped = step({**spent, "progress_rounds": MAX_PROGRESS_ROUNDS})
    assert "progress_rounds" not in capped  # tope: nunca un bucle sin fin
    assert step({"attempt": 0, "previous_ci": []})["next"] == "implement"  # con cupo, como siempre


def test_when_everything_passes_the_verdict_needs_no_agent(repo: Path, tmp_path: Path) -> None:
    """GREEN-1 (0.173.0, decisión de la persona): de FACT-54 a FACT-79 el verificador costó 113 USD en 266
    llamadas, muchas solo para leer un informe en verde. Con todas las pruebas ejecutadas y pasadas y todos
    los requisitos verificados, el veredicto lo da la herramienta. Con un fallo decide el agente."""
    from tests.conftest import BUGGY_CODE

    def with_switch(path: Path, script: dict[str, list[Any]]) -> tuple[Factory, FakeRunner]:
        runner = FakeRunner(script)
        ws = GitWorkspace(repo, path / "qe-hidden", SOURCES)
        return Factory(runner, Registry(), ws, SliceConfig(item="CALC-1", green_fast=True)), runner

    (tmp_path / "rojo").mkdir()
    red, red_runner = with_switch(tmp_path / "rojo", base_script() | {
        "developer": [developer(BUGGY_CODE), _touch_up(1, BUGGY_CODE)], "qe_verifier": [FAIL, FAIL],
    })  # fmt: skip
    red._rehearse = lambda *a: []  # type: ignore[method-assign]
    red.run()
    assert "qe_verifier" in [c.role for c in red_runner.calls]  # con un fallo, juzga el agente
    git(repo, "checkout", "-q", "dev")

    (tmp_path / "verde").mkdir()
    f, runner = with_switch(tmp_path / "verde", base_script() | {"developer": [developer(GOOD_CODE)]})
    assert f.run()["status"] == "merged"
    assert "qe_verifier" not in [c.role for c in runner.calls]
    assert "GREEN-1" in str(f.registry.events("CALC-1"))


def test_the_qe_fixes_its_tests_on_top_of_them_and_returns_only_what_changes(
    repo: Path, tmp_path: Path
) -> None:
    """PATCH-1 (0.174.0, decisión de la persona): al corregir, el QE no veía sus pruebas y las reescribía
    enteras de memoria: en FACT-79, 12 llamadas y 28 USD, y cada reescritura podía romper lo que ya iba bien.
    Ahora las recibe y, del fichero que no cambia, devuelve solo «=»: la fábrica conserva el que tiene."""
    from tests.conftest import BUGGY_CODE

    nothing = StrategyOutput(
        strategy=strategy_payload(), test_files=[HiddenTestFile(path="test_calc_hidden.py", content="=")]
    )
    script = base_script() | {
        "developer": [developer(BUGGY_CODE), _touch_up(1, BUGGY_CODE)],
        "qe_verifier": [FAIL, FAIL, PASS],
        "qe_triage": [_blame("tests")],
        "qe_strategy": [STRATEGY, nothing],
    }
    f, runner = build(repo, tmp_path, script)
    f._rehearse = lambda *a: []  # type: ignore[method-assign]
    f.run()
    fix = [c.prompt for c in runner.calls if c.role == "qe_strategy"][1]
    assert (
        "# Tus pruebas actuales" in fix
        and "## `test_calc_hidden.py` (suite blackbox)" in fix
        and HIDDEN_TESTS in fix
    )
    kept = f.workspace.hidden_test_files()
    assert [(x.suite, x.path, x.content) for x in kept] == [("blackbox", "test_calc_hidden.py", HIDDEN_TESTS)]


def test_a_test_path_written_with_its_suite_in_front_still_counts_as_on_the_app(tmp_path: Path) -> None:
    """PATH-2 (0.176.0): en FACT-80 el QE escribió la ruta de sus casos como `blackbox/tests/…`, tal como la
    fábrica se la enseñaba al corregir. El fichero no se encontró entre las pruebas sobre la app: «0 de 5
    criterios comprobados en la app», cinco encargos al QE de añadir pruebas que ya existían y la CI rechazó
    la entrega aceptada. La suite delante de la ruta se quita, en los ficheros y en los casos."""
    from factory.control_plane.workflow import plain_test_paths

    given = strategy_payload()
    cases = [tc.model_copy(update={"path": "blackbox/" + tc.path}) for tc in given.test_cases]
    out = plain_test_paths(StrategyOutput(
        strategy=given.model_copy(update={"test_cases": cases}),
        test_files=[HiddenTestFile(path="blackbox/test_calc_hidden.py", content=HIDDEN_TESTS),
                    HiddenTestFile(path="./src/a.test.ts", content="// nativa\n", suite="native")],
    ))  # fmt: skip
    assert [(f.suite, f.path) for f in out.test_files] == [("blackbox", "test_calc_hidden.py"),
                                                           ("native", "src/a.test.ts")]  # fmt: skip
    assert {tc.path for tc in out.strategy.test_cases} == {"test_calc_hidden.py"}
    ws = GitWorkspace(tmp_path / "repo", tmp_path / "qe-hidden", SOURCES)
    ws.write_hidden_tests(out.test_files)
    assert all((ws.hidden_dir / "blackbox" / tc.path).is_file() for tc in out.strategy.test_cases)
    from factory.contracts.models import QualityStrategy, RequirementsSpecification
    from factory.control_plane.acceptance import app_evidence
    from tests.conftest import env

    wrong = given.model_copy(update={"test_cases": cases})  # una estrategia ya guardada con la ruta así
    stored = QualityStrategy(envelope=env("C08", "C08-CALC-1"), payload=wrong)
    spec = RequirementsSpecification(envelope=env("C04", "C04-CALC-1"), payload=spec_payload())
    assert all(e["en_la_app"] for e in app_evidence(spec, stored, [], ws.hidden_dir))
    same = plain_test_paths(STRATEGY)  # lo que ya venía bien no cambia
    assert same == STRATEGY


def test_the_saved_tests_can_be_read_back_as_they_are(tmp_path: Path, repo: Path) -> None:
    """PATCH-1: las pruebas guardadas se leen tal cual, con su suite y su ruta, para corregir sobre ellas."""
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    ws.write_hidden_tests([
        HiddenTestFile(path="test_a.py", content="a = 1\n"),
        HiddenTestFile(path="doubles/ine.py", content="PORT = 8000\n"),
        HiddenTestFile(path="src/a.test.ts", content="// nativa\n", suite="native"),
    ])  # fmt: skip
    found = {(x.suite, x.path): x.content for x in ws.hidden_test_files()}
    assert found == {("blackbox", "test_a.py"): "a = 1\n", ("blackbox", "doubles/ine.py"): "PORT = 8000\n",
                     ("native", "src/a.test.ts"): "// nativa\n"}  # fmt: skip
