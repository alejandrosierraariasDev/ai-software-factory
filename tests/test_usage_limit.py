"""Cupo de Claude agotado: todo se queda como está y se sigue sola, en el paso exacto, cuando se renueva."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from factory.agents.outputs import SliceProposal, TriageOutput
from factory.agents.runner import (
    AgentCall,
    FakeRunner,
    UsageLimitReached,
    detect_limit,
    parse_claude_output,
)
from factory.control_plane.queue import TRIAGED, resume_at, resume_text
from factory.control_plane.registry import Registry
from factory.control_plane.release import Progress, ReleaseResult, release_progress, run_with_release
from factory.control_plane.workflow import Factory, SliceConfig
from factory.workspace import GitWorkspace
from tests.conftest import GOOD_CODE, git
from tests.test_queue_intake import FakeJira, _queue
from tests.test_workflow_e2e import PASS, SOURCES, base_script, developer

NOW = datetime(2026, 12, 8, 18, 0, tzinfo=UTC).timestamp()


def _utc(ts: float | None) -> str:
    assert ts is not None
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d %H:%M")


# ------------------------------------------------------------------ reconocer el aviso


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Claude AI usage limit reached|1796760000", "2026-12-08 20:00"),
        ("You've hit your session limit · resets 9pm (Europe/Madrid)", "2026-12-08 20:00"),
        ("You've hit your limit · resets 7:30pm", "2026-12-08 19:30"),
        ("You've hit your weekly limit · resets Dec 12, 5am (Europe/Madrid)", "2026-12-12 04:00"),
        ("You've hit your session limit · resets 3pm (Europe/Madrid)", "2026-12-09 14:00"),  # ya pasó hoy
        # 0.50.0: el aviso nuevo de Claude Code, que la fábrica trataba como un fallo y bloqueaba la historia
        (
            "api_error_status=429; result=You've hit your 5-hour limit · resets 2:30am (UTC)",
            "2026-12-09 02:30",
        ),
    ],
)
def test_reset_time_is_read_from_the_message(text: str, expected: str) -> None:
    limit = detect_limit(text, NOW)
    assert limit is not None and _utc(limit.resets_at) == expected


def test_limit_without_time_retries_in_half_an_hour_and_other_errors_are_not_limits() -> None:
    limit = detect_limit("Opus limit reached", NOW)
    assert limit is not None and limit.resets_at is None
    assert resume_at(limit, NOW) == NOW + 30 * 60
    assert detect_limit("connection reset by peer", NOW) is None
    assert "20:02" in resume_text(UsageLimitReached("x", NOW + 3600), NOW)  # 19:00 UTC → 20:02 en Madrid


def test_runner_turns_the_error_into_a_pause() -> None:
    from factory.agents.roles import ROLES

    call = AgentCall(role="po", model="m", prompt="p", output_model=ROLES["po"].output_model)
    out = '{"is_error": true, "result": "You\'ve hit your session limit · resets 9pm (Europe/Madrid)"}'
    with pytest.raises(UsageLimitReached):
        parse_claude_output(out, call)


# ------------------------------------------------------------------ la entrega sigue en el paso exacto


def _limit(call: AgentCall) -> Any:
    raise UsageLimitReached("You've hit your session limit", NOW)


def test_slice_resumes_at_the_exact_step(repo: Path, tmp_path: Path) -> None:
    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    first = FakeRunner(base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [_limit]})
    with pytest.raises(UsageLimitReached):
        Factory(first, registry, ws, SliceConfig(item="CALC-1")).run(checkpointer=saver)
    done_before = [c.role for c in first.calls]
    assert "developer" in done_before

    # Otra vuelta (otra máquina): solo quedan las respuestas de lo que faltaba.
    second = FakeRunner({"qe_verifier": [PASS], "po_acceptance": base_script()["po_acceptance"]})
    final = Factory(second, registry, ws, SliceConfig(item="CALC-1")).run(checkpointer=saver)
    assert final["status"] == "merged"
    assert [c.role for c in second.calls][0] == "qe_verifier"  # nada de lo anterior se repite
    assert "developer" not in [c.role for c in second.calls]
    assert any(e["kind"] == "resumed" for e in registry.events("CALC-1"))
    assert (repo / "src" / "calc.py").read_text() == GOOD_CODE


# ------------------------------------------------------------------ la cola deja todo como está


def test_queue_keeps_everything_and_resumes_after_the_pause() -> None:
    jira = FakeJira()
    key = jira.add("Portada", labels=(TRIAGED,))
    calls: list[str] = []

    def run_item(k: str, sources: dict[str, str]) -> str:
        calls.append(k)
        if len(calls) == 1:
            raise UsageLimitReached("You've hit your session limit", NOW + 3600)
        return "released"

    q, _ = _queue(jira, [])
    q.run_item = run_item
    with pytest.raises(UsageLimitReached):
        q.tick()
    assert jira.labels_of(key) == {TRIAGED}  # sin escalar ni etiquetas
    assert jira.status(key) != "Bloqueada"
    assert q.tick().action == "built" and jira.status(key) == "Finalizada"


def test_limit_during_triage_also_pauses() -> None:
    jira = FakeJira()
    jira.add("Grande")
    q, _ = _queue(jira, [_limit, TriageOutput(single=True, slices=[SliceProposal(
        title="t", story="s", acceptance_criteria=["a"])])])  # fmt: skip
    with pytest.raises(UsageLimitReached):
        q.tick()
    assert q.tick().action == "built"


# ------------------------------------------------------------------ el paso a producción no se repite


def test_release_resumes_without_repeating_or_opening_more_fixes() -> None:
    reg = Registry()
    reg.log_event("FACT-1", "merged", {})
    reg.log_event("FACT-1", "release_failed", {"fix_item": "FACT-1-fix1", "failures": ["spike_p95_ms"]})
    reg.log_event("FACT-1-fix1", "merged", {})
    p = release_progress(reg, "FACT-1")
    assert p == Progress("FACT-1-fix1", ("spike_p95_ms",), 1, True)
    slices: list[str] = []
    status, _ = run_with_release(
        "FACT-1", {}, run_slice=lambda i, s: slices.append(i) or "merged",
        release=lambda _: ReleaseResult("released"), progress=p,
    )  # fmt: skip
    assert status == "released" and slices == []  # el arreglo ya estaba en dev: solo falta subir
    reg.log_event("FACT-1", "released", {})
    assert release_progress(reg, "FACT-1").released


def test_new_factory_version_gives_fresh_release_fixes_and_keeps_the_current_one() -> None:
    """RELEASE-8 (0.38.0): agotados los arreglos se bloquea; la versión siguiente no se rinde de entrada."""
    reg = Registry()
    for n in (1, 2, 3):
        reg.log_event("FACT-8", "release_failed", {"fix_item": f"FACT-8-fix{n}", "failures": ["soak"]})
    reg.log_event("FACT-8", "build_escalated", {"version": "0.37.0"})
    p = release_progress(reg, "FACT-8")
    assert p.current == "FACT-8-fix3" and p.releases_failed == 0


def test_resume_without_the_saved_commits_starts_again(repo: Path, tmp_path: Path) -> None:
    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    first = FakeRunner(base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [_limit]})
    with pytest.raises(UsageLimitReached):
        Factory(first, registry, ws, SliceConfig(item="CALC-1")).run(checkpointer=saver)
    # La vuelta se cortó sin guardar la rama: sus commits no existen en la copia nueva.
    git(repo, "checkout", "-q", "dev")
    git(repo, "branch", "-q", "-D", "feature/CALC-1")
    git(repo, "reflog", "expire", "--expire=now", "--all")
    git(repo, "gc", "-q", "--prune=now")
    again = FakeRunner(base_script() | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS]})
    final = Factory(again, registry, ws, SliceConfig(item="CALC-1")).run(checkpointer=saver)
    assert final["status"] == "merged"
    assert [c.role for c in again.calls][0] == "po"  # empieza de nuevo, sin «bad object»
    assert any(e["kind"] == "resume_discarded" for e in registry.events("CALC-1"))


def test_blocked_in_development_resumes_there_with_a_new_version(repo: Path, tmp_path: Path) -> None:
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import FAIL

    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    cfg = SliceConfig(item="CALC-1", max_attempts=1, architect_attempts=0)  # sin el Arquitecto (ARCH-1)
    first = FakeRunner(base_script() | {"developer": [developer(BUGGY_CODE)], "qe_verifier": [FAIL]})
    assert Factory(first, registry, ws, cfg).run(checkpointer=saver)["status"] == "escalated"

    # Versión nueva: ni spec, ni stack, ni pruebas otra vez; el Developer sigue con los fallos de su entrega.
    def fix(call: AgentCall) -> Any:
        from factory.agents.outputs import DeveloperOutput, FileChange

        assert call.cwd is not None and (call.cwd / "src" / "calc.py").read_text() == BUGGY_CODE
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    second = FakeRunner(
        {"developer": [fix], "qe_verifier": [PASS], "po_acceptance": base_script()["po_acceptance"]}
    )
    final = Factory(second, registry, ws, cfg).run(checkpointer=saver)
    assert final["status"] == "merged"
    # el Architect ayuda antes (HELP-1); TRIAGE-2 (0.170.0): y antes que nadie, el repaso de culpa
    dev = [c for c in second.calls if c.role not in ("architect_help", "qe_triage")]
    assert [c.role for c in second.calls][:3] == ["qe_triage", "architect_help", "developer"]
    assert "Fallos a corregir" in dev[0].prompt
    assert any(e["data"].get("rule") == "RESUME-1" for e in registry.events("CALC-1"))


def test_blocked_for_running_out_of_developer_resumes_with_the_architect(repo: Path, tmp_path: Path) -> None:
    """0.47.0 (ARCH-1): una versión nueva reanuda con el Arquitecto, sin otros tres intentos del Developer."""
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import FAIL

    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    first = FakeRunner(base_script() | {"developer": [developer(BUGGY_CODE)], "qe_verifier": [FAIL]})
    cfg0 = SliceConfig(item="CALC-1", max_attempts=1, architect_attempts=0)
    assert Factory(first, registry, ws, cfg0).run(checkpointer=saver)["status"] == "escalated"

    def fix(call: AgentCall) -> Any:
        from factory.agents.outputs import DeveloperOutput, FileChange

        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    second = FakeRunner(
        {"architect_fix": [fix], "qe_verifier": [PASS], "po_acceptance": base_script()["po_acceptance"]}
    )
    cfg = SliceConfig(item="CALC-1", max_attempts=1)
    assert Factory(second, registry, ws, cfg).run(checkpointer=saver)["status"] == "merged"
    # TRIAGE-2 (0.170.0): antes va el repaso de culpa; si no culpa a las pruebas, sigue el Arquitecto
    assert [c.role for c in second.calls][:2] == ["qe_triage", "architect_fix"]


def test_a_foreign_failure_in_development_keeps_the_best_delivery(repo: Path, tmp_path: Path) -> None:
    """0.50.0 (RESUME-2): un fallo ajeno al código (p. ej. el cupo) en desarrollo ya no borra lo hecho."""
    from factory.agents.runner import AgentError
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import FAIL

    def down(call: AgentCall) -> Any:
        raise AgentError("Contenedor terminó con 1", kind="infra")

    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    cfg = SliceConfig(item="CALC-1", architect_attempts=0)
    first = FakeRunner(
        base_script() | {"developer": [developer(BUGGY_CODE), *[down] * 6], "qe_verifier": [FAIL],
                         "architect_help": [down] * 6}
    )  # fmt: skip
    assert Factory(first, registry, ws, cfg).run(checkpointer=saver)["status"] == "escalated"

    def fix(call: AgentCall) -> Any:
        from factory.agents.outputs import DeveloperOutput, FileChange

        assert call.cwd is not None and (call.cwd / "src" / "calc.py").read_text() == BUGGY_CODE
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    second = FakeRunner(
        {"developer": [fix], "architect_help": base_script().get("architect_help", []) or [_help()],
         "qe_verifier": [PASS], "po_acceptance": base_script()["po_acceptance"]}
    )  # fmt: skip
    assert Factory(second, registry, ws, cfg).run(checkpointer=saver)["status"] == "merged"
    assert "po" not in [c.role for c in second.calls]  # no vuelve a empezar por el análisis


def _help() -> Any:
    from factory.agents.outputs import ArchitectHelpOutput

    return ArchitectHelpOutput(diagnosis="d", instructions=["i"])


def test_a_new_version_gives_the_qe_a_new_quota_too(repo: Path, tmp_path: Path) -> None:
    """0.62.0 (RESUME-3): FACT-11 se reanudaba con ACCEPT-5 agotado: el PO volvía a rechazar por falta de
    pruebas en la app y el rechazo iba al código, que estaba bien, en vez de al QE."""
    from factory.agents.outputs import AcceptanceOutput, DeveloperOutput, FileChange
    from factory.demo import po_accepts
    from tests.test_workflow_e2e import STRATEGY

    def reject(call: AgentCall) -> AcceptanceOutput:
        out = po_accepts(call)
        first = out.checks[0].model_copy(update={"verdict": "reject", "observed": "no se ejecutó en la app"})
        return AcceptanceOutput(checks=[first, *out.checks[1:]], verdict="reject")

    native = STRATEGY.model_copy(
        update={"test_files": [f.model_copy(update={"suite": "native"}) for f in STRATEGY.test_files]}
    )
    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    cfg = SliceConfig(item="CALC-1", max_attempts=1, architect_attempts=0)
    first = FakeRunner(base_script() | {
        "developer": [developer(GOOD_CODE)], "qe_strategy": [native] * 3, "qe_verifier": [PASS] * 3,
        "po_acceptance": [reject] * 3,
    })  # fmt: skip
    assert Factory(first, registry, ws, cfg).run(checkpointer=saver)["status"] == "escalated"

    def same(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n")
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    second = FakeRunner({
        "developer": [same], "qe_verifier": [PASS, PASS], "qe_strategy": [STRATEGY],
        "po_acceptance": [reject, po_accepts],
    })  # fmt: skip
    final = Factory(second, registry, ws, cfg).run(checkpointer=saver)
    assert final["status"] == "merged", final.get("escalation_reason")
    assert "qe_strategy" in [c.role for c in second.calls]


def test_a_new_version_also_clears_the_agent_failure_counters(repo: Path, tmp_path: Path) -> None:
    """0.76.0 (COUNT-1): FACT-24 se reanudó con la cuenta de salidas no válidas heredada; el primer tropiezo
    de la versión nueva la habría vuelto a bloquear por EX-09."""
    from factory.agents.runner import AgentError
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import FAIL

    def bad(call: AgentCall) -> Any:
        raise AgentError("Sin salida estructurada", kind="invalid_output")

    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    cfg = SliceConfig(item="CALC-1", max_attempts=3, architect_attempts=0)
    first = FakeRunner(
        base_script() | {"developer": [developer(BUGGY_CODE), bad, bad], "qe_verifier": [FAIL]}
    )
    out = Factory(first, registry, ws, cfg).run(checkpointer=saver)
    assert out["status"] == "escalated" and "EX-09" in str(out.get("escalation_reason"))

    def fix(call: AgentCall) -> Any:
        from factory.agents.outputs import DeveloperOutput, FileChange

        assert call.cwd is not None
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE)
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    second = FakeRunner({
        "developer": [bad, fix], "qe_verifier": [PASS],
        "po_acceptance": base_script()["po_acceptance"],
    })  # fmt: skip
    final = Factory(second, registry, ws, cfg).run(checkpointer=saver)
    assert final["status"] == "merged", final.get("escalation_reason")


def test_every_counter_is_reset_on_resume_or_kept_on_purpose() -> None:
    """LEARN-2 (0.77.0): un aprendizaje que se repite se convierte en prueba. Los puntos 96 y 110 fueron el
    mismo olvido (un contador nuevo que no volvía a cero al reanudar); ya no puede volver a pasar."""
    from typing import get_type_hints

    from factory.control_plane.workflow import RESUME_KEEPS, RESUME_RESETS, SliceState

    counters = {k for k, t in get_type_hints(SliceState).items() if t is int}
    assert counters - set(RESUME_RESETS) - RESUME_KEEPS == set(), "contador sin decidir en la reanudación"
    assert not set(RESUME_RESETS) & RESUME_KEEPS


def test_the_qe_fixes_its_tests_at_most_twice_per_part_even_after_unblocking(
    repo: Path, tmp_path: Path
) -> None:
    """LIGHT-2 (0.108.0, decisión de la persona): en FACT-43 el QE corrigió sus pruebas 10 veces, porque
    cada desbloqueo le reponía el cupo (RESUME-4 lo reanudaba con el QE). El cupo es por parte: agotado,
    se reanuda con el código y el QE no vuelve a corregir."""
    from factory.contracts.models import Behavior, EvidenceFinding
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import STRATEGY, VerifierOutput

    fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-1", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-1", input="portada", expected="4 tarjetas",
                              actual="el localizador solo encuentra 2"),
        )],
    )  # fmt: skip
    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    cfg = SliceConfig(item="CALC-1", architect_attempts=0)
    first = FakeRunner(base_script() | {
        "developer": [developer(BUGGY_CODE)], "qe_strategy": [STRATEGY] * 3, "qe_verifier": [fault] * 3,
    })  # fmt: skip
    assert Factory(first, registry, ws, cfg).run(checkpointer=saver)["status"] == "escalated"

    second = FakeRunner({"qe_strategy": [STRATEGY] * 3, "qe_verifier": [PASS] * 3, "developer": [],
                         "po_acceptance": base_script()["po_acceptance"]})  # fmt: skip
    Factory(second, registry, ws, cfg).run(checkpointer=saver)
    first_fixes = sum(c.role == "qe_strategy" for c in first.calls) - 1  # la primera no es corrección
    assert first_fixes == 2
    # EXTRA-1 (0.124.0, decisión de la persona): con el cupo gastado, cada desbloqueo da al QE UNA corrección
    # más, con Opus (antes iba al Arquitecto, que no toca pruebas); los desbloqueos por versión la limitan
    qe = [c for c in second.calls if c.role == "qe_strategy"]
    assert len(qe) == 1 and qe[0].model == "claude-opus-5-5"
    assert "EXTRA-1" in str(registry.events("CALC-1"))


def test_on_resume_the_quick_look_goes_before_the_architect(repo: Path, tmp_path: Path) -> None:
    """TRIAGE-2 (0.170.0): FACT-79 agotó al Developer con la app correcta (la prueba medía la animación antes
    de tiempo) y cada reanudación iba derecha al Arquitecto; el repaso de culpa solo llegaba tras otra ronda
    suya. Al reanudar, el repaso va primero: si culpa a las pruebas, corrige el QE sin el Arquitecto."""
    from factory.agents.outputs import BlameOutput
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import FAIL, STRATEGY, _touch_up

    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    first = FakeRunner(base_script() | {
        "developer": [developer(BUGGY_CODE), _touch_up(1, BUGGY_CODE)], "qe_verifier": [FAIL] * 3,
    })  # fmt: skip
    one = Factory(first, registry, ws, SliceConfig(item="CALC-1", architect_attempts=0))
    one._rehearse = lambda *a: []  # type: ignore[method-assign]
    final = one.run(checkpointer=saver)
    assert final["status"] == "escalated" and "Developer agotados" in final["escalation_reason"]
    assert "qe_triage" not in [c.role for c in first.calls]  # sin Arquitecto que ahorrar, no hay repaso
    registry.log_event("CALC-1", "auto_retry", {"role": "orchestrator", "from": "0.1.0", "to": "0.2.0"})

    blame = BlameOutput(blame="tests", reason="la espera de la prueba vuelve antes de que acabe la animación")
    second = FakeRunner({"qe_triage": [blame], "qe_strategy": [STRATEGY] * 3, "qe_verifier": [PASS] * 3,
                         "developer": [], "po_acceptance": base_script()["po_acceptance"]})  # fmt: skip
    two = Factory(second, registry, ws, SliceConfig(item="CALC-1", architect_attempts=2))
    two._rehearse = lambda *a: []  # type: ignore[method-assign]
    two.run(checkpointer=saver)
    roles = [c.role for c in second.calls]
    assert roles[:2] == ["qe_triage", "qe_strategy"] and "architect_fix" not in roles
    assert "vuelve antes de que acabe la animación" in second.calls[1].prompt
    assert "TRIAGE-1" in str(registry.events("CALC-1"))


def test_a_checked_diagnosis_goes_straight_to_the_qe_once(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DIAG-1 (0.171.0): en FACT-79 el fallo de la prueba se reprodujo en un navegador real, pero el repaso de
    culpa (TRIAGE-2) no lo vio y el Arquitecto gastó 80 min más sobre un código correcto. Un diagnóstico
    comprobado, escrito para esa parte, va derecho al QE al reanudar, sin repaso ni Arquitecto, y una sola
    vez: si no basta, la parte sigue su camino normal."""
    from factory.control_plane import workflow
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import FAIL, STRATEGY, _touch_up

    monkeypatch.setattr(workflow, "DIAGNOSES", tmp_path / "diagnoses")
    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    first = FakeRunner(base_script() | {
        "developer": [developer(BUGGY_CODE), _touch_up(1, BUGGY_CODE)], "qe_verifier": [FAIL] * 3,
    })  # fmt: skip
    one = Factory(first, registry, ws, SliceConfig(item="CALC-1", architect_attempts=0))
    one._rehearse = lambda *a: []  # type: ignore[method-assign]
    assert one.run(checkpointer=saver)["status"] == "escalated"
    (tmp_path / "diagnoses").mkdir()
    (tmp_path / "diagnoses" / "CALC-1.md").write_text("settle() lee el reposo antes que la condición")

    second = FakeRunner({"qe_strategy": [STRATEGY] * 3, "qe_verifier": [PASS] * 3, "developer": [],
                         "po_acceptance": base_script()["po_acceptance"]})  # fmt: skip
    two = Factory(second, registry, ws, SliceConfig(item="CALC-1", architect_attempts=2))
    two._rehearse = lambda *a: []  # type: ignore[method-assign]
    two.run(checkpointer=saver)
    assert second.calls[0].role == "qe_strategy"
    assert not {"qe_triage", "architect_fix"} & {c.role for c in second.calls}
    assert "Diagnóstico comprobado" in second.calls[0].prompt
    assert "settle() lee el reposo antes que la condición" in second.calls[0].prompt
    assert "DIAG-1" in str(registry.events("CALC-1"))
    assert two._diagnosis() == ""  # el mismo texto no se aplica dos veces


def test_a_new_factory_version_gives_the_qe_its_corrections_back(repo: Path, tmp_path: Path) -> None:
    """QUOTA-1 (0.114.0): FACT-55 tenía el fallo en las pruebas del QE y el cupo de correcciones gastado; con
    LIGHT-2 ni una versión nueva se lo reponía y solo iba al Arquitecto, que no puede tocarlas. Un desbloqueo
    de la misma versión no repone el cupo; un reintento con otra versión, sí."""
    from factory.contracts.models import Behavior, EvidenceFinding
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import STRATEGY, VerifierOutput

    fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-1", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-1", input="portada", expected="4 tarjetas",
                              actual="el localizador solo encuentra 2"),
        )],
    )  # fmt: skip
    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    cfg = SliceConfig(item="CALC-1", architect_attempts=0)
    first = FakeRunner(base_script() | {
        "developer": [developer(BUGGY_CODE)], "qe_strategy": [STRATEGY] * 3, "qe_verifier": [fault] * 3,
    })  # fmt: skip
    assert Factory(first, registry, ws, cfg).run(checkpointer=saver)["status"] == "escalated"
    registry.log_event("CALC-1", "auto_retry", {"role": "orchestrator", "from": "0.1.0", "to": "0.2.0"})

    second = FakeRunner({"qe_strategy": [STRATEGY] * 3, "qe_verifier": [PASS] * 3, "developer": [],
                         "po_acceptance": base_script()["po_acceptance"]})  # fmt: skip
    Factory(second, registry, ws, cfg).run(checkpointer=saver)
    assert second.calls and second.calls[0].role == "qe_strategy"
    assert "el localizador solo encuentra 2" in second.calls[0].prompt
    assert "RESUME-4" in str(registry.events("CALC-1"))


def test_the_qe_corrections_come_back_with_a_new_version_even_without_a_retry_event(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QUOTA-2 (0.115.0): en FACT-55 la vuelta con la versión vieja desbloqueó la parte justo antes de
    terminar, y la vuelta nueva la tomó sin evento de «reintento»: el cupo no se repuso. Cuenta la versión
    con la que se gastó el cupo, no el evento."""
    import factory.control_plane.workflow as wf
    from factory.contracts.models import Behavior, EvidenceFinding
    from tests.conftest import BUGGY_CODE
    from tests.test_workflow_e2e import STRATEGY, VerifierOutput

    fault = VerifierOutput(
        recommendation="FAIL",
        findings=[EvidenceFinding(
            id="FIND-1", test_id="TC-CALC-1", severity="high", root_cause_phase="test",
            behavior=Behavior(requirement_id="REQ-CALC-1", input="portada", expected="4 tarjetas",
                              actual="el localizador solo encuentra 2"),
        )],
    )  # fmt: skip
    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    cfg = SliceConfig(item="CALC-1", architect_attempts=0)
    monkeypatch.setattr(wf, "methodology_version", lambda: "0.1.0")
    first = FakeRunner(base_script() | {
        "developer": [developer(BUGGY_CODE)], "qe_strategy": [STRATEGY] * 3, "qe_verifier": [fault] * 3,
    })  # fmt: skip
    assert Factory(first, registry, ws, cfg).run(checkpointer=saver)["status"] == "escalated"

    def again() -> FakeRunner:
        return FakeRunner({"qe_strategy": [STRATEGY] * 3, "qe_verifier": [fault] * 3, "developer": [],
                           "po_acceptance": base_script()["po_acceptance"]})  # fmt: skip

    same = again()  # misma versión: el cupo sigue gastado (LIGHT-2)
    Factory(same, registry, ws, cfg).run(checkpointer=saver)
    assert [c.role for c in same.calls].count("qe_strategy") == 1  # EXTRA-1: solo una más
    monkeypatch.setattr(wf, "methodology_version", lambda: "0.2.0")
    newer = again()
    Factory(newer, registry, ws, cfg).run(checkpointer=saver)
    assert newer.calls and newer.calls[0].role == "qe_strategy"
    assert newer.calls[0].model == "claude-sonnet-5-5"  # cupo nuevo: primera corrección con Sonnet


def test_blocked_by_a_clash_with_dev_resumes_at_the_merge_not_from_scratch(
    repo: Path, tmp_path: Path
) -> None:
    """SYNC-3 (0.158.0): FACT-76 se bloqueó al integrar dev con todo aceptado (90 %) y, al reanudar, empezó de
    cero: análisis, pruebas y desarrollo otra vez. Mismo tipo que RESUME-1 (lo ya hecho no se repite): ahora
    se reanuda en la integración."""
    from factory.agents.outputs import DeveloperOutput, FileChange

    here = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    git(repo, "checkout", "-q", "-b", "otro-item")
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "calc.py").write_text("def otra() -> int:\n    return 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "otro item ya en dev")
    git(repo, "update-ref", "refs/remotes/origin/dev", "HEAD")
    git(repo, "checkout", "-q", here)

    def gives_up(call: AgentCall) -> Any:
        return DeveloperOutput(files_changed=[])

    def resolves(call: AgentCall) -> Any:
        assert call.cwd is not None and "<<<<<<< " in (call.cwd / "src" / "calc.py").read_text()
        (call.cwd / "src" / "calc.py").write_text(GOOD_CODE + "\n\ndef otra() -> int:\n    return 1\n")
        return DeveloperOutput(files_changed=[FileChange(path="src/calc.py", change="modify")])

    saver = SqliteSaver(sqlite3.connect(tmp_path / "checkpoints.db", check_same_thread=False))
    registry = Registry()
    ws = GitWorkspace(repo, tmp_path / "qe-hidden", SOURCES)
    cfg = SliceConfig(item="CALC-1")
    first = FakeRunner(
        base_script()
        | {"developer": [developer(GOOD_CODE)], "qe_verifier": [PASS], "architect_fix": [gives_up]}
    )
    blocked = Factory(first, registry, ws, cfg).run(checkpointer=saver)
    assert blocked["status"] == "escalated" and blocked["escalation_reason"].startswith("SYNC-1")

    second = FakeRunner(
        {"architect_fix": [resolves], "qe_verifier": [PASS], "po_acceptance": base_script()["po_acceptance"]}
    )
    final = Factory(second, registry, ws, cfg).run(checkpointer=saver)
    assert final["status"] == "merged", final.get("escalation_reason")
    assert [c.role for c in second.calls][0] == "architect_fix"  # ni análisis, ni pruebas, ni desarrollo
    assert not {"po", "qe_strategy", "developer"} & {c.role for c in second.calls}
    assert any(e["data"].get("rule") == "SYNC-3" for e in registry.events("CALC-1"))
