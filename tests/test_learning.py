"""0.70.0 (LEARN-1): la fábrica apunta dónde gasta tokens y tiempo para poder aprender de ello."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from factory.agents.runner import AgentResult
from factory.cli import delivery_figures


class _Out(BaseModel):
    ok: bool = True


def test_a_call_reports_its_tokens_time_and_cost() -> None:
    raw = {
        "usage": {
            "input_tokens": 10,
            "cache_read_input_tokens": 900,
            "cache_creation_input_tokens": 100,
            "output_tokens": 50,
        },
        "duration_ms": 61500,
    }
    res = AgentResult(output=_Out(), session_id="s", model="m", cost_usd=0.42, raw=raw)
    assert res.usage == {
        "tokens_in": 10,
        "tokens_cache": 1000,
        "tokens_out": 50,
        "seconds": 61.5,
        "cost_usd": 0.42,
    }
    assert AgentResult(output=_Out(), session_id="s", model="m").usage == {}


class _Registry:
    def __init__(self, events: list[dict[str, Any]]) -> None:
        self._events = events

    def events(self, key: str) -> list[dict[str, Any]]:
        return self._events


def test_delivery_figures_show_where_tokens_and_time_go() -> None:
    call = "agent_call"
    events = [
        {
            "kind": call,
            "data": {"role": "developer", "usage": {"tokens_in": 100, "tokens_out": 900, "seconds": 600}},
        },
        {
            "kind": call,
            "data": {"role": "developer", "usage": {"tokens_cache": 4000, "seconds": 300, "cost_usd": 2}},
        },
        {
            "kind": call,
            "data": {"role": "qe_verifier", "usage": {"tokens_in": 50, "seconds": 120, "cost_usd": 0.25}},
        },
        {"kind": call, "data": {"role": "po"}},  # llamada antigua, sin cifras: no rompe nada
    ]
    f = delivery_figures(_Registry(events), "X-1")
    assert f["tokens_por_agente"] == {"developer": 5000, "qe_verifier": 50}
    assert f["minutos_por_agente"] == {"developer": 15.0, "qe_verifier": 2.0}
    assert f["coste_usd"] == 2.25
    assert f["llamadas_a_agentes"] == 4


def test_the_generation_analysis_is_computed_not_written_by_hand() -> None:
    """0.84.0 (LEARN-3): el análisis de FACT-16 se hizo a mano; ahora lo saca `factory analisis`."""
    from factory.cli import block_cause, generation_analysis

    events = [
        {
            "kind": "agent_call",
            "data": {"role": "architect_fix", "usage": {"tokens_in": 900, "seconds": 3600}},
        },
        {"kind": "agent_call", "data": {"role": "developer", "usage": {"tokens_in": 100, "cost_usd": 1.5}}},
        {"kind": "escalated", "data": {"reason": "EX-07: El agente architect_fix no respondió en 60 min"}},
        {"kind": "escalated", "data": {"reason": "El Arquitecto escala: las pruebas del QE no encuentran"}},
    ]
    table = generation_analysis(_Registry(events), ["X-1"])
    assert "| architect_fix | 60 | 90 % |" in table
    assert "| agente sin responder | 1 |" in table and "| pruebas del QE | 1 |" in table
    assert "**1.5**" in table
    assert block_cause("EX-07: Contenedor terminó con 139: sin mensaje") == "agente caído"
    assert block_cause("algo nuevo") == "otra"


def test_each_block_is_counted_by_its_real_cause() -> None:
    """0.95.0 (BLOCK-1): «el QE pide escalar» contaba como prueba del QE cuando es el código que no pasa la
    verificación; así salían 45 bloqueos «del QE» de 85 cuando fueron 5. Cada forma de motivo que ha
    escrito la fábrica cae en su causa, y lo que añade el Arquitecto al escalar no cambia la de la fábrica."""
    from factory.cli import block_cause

    cases = {
        "el QE pide escalar; requisito:REQ-A11Y-1=VERIFIED_FAILED": "código",
        "2 intentos del Developer agotados · El Arquitecto escala: The QE's tests": "código",
        "Estrategia del QE inválida dos veces: LOCATE-1": "pruebas del QE",
        "Harness del QE: fuera de qa/phases: .scratch/bl.json": "pruebas del QE",
        "FIX-11: 2 correcciones del QE sin acabar con el fallo": "pruebas del QE",
        "QE1=PASS QE2=ESCALATE reglas=FAIL": "segunda opinión del QE en desacuerdo",
        "falta:BD-2: la spec no exige que el servidor MCP sea el oficial": "especificación incompleta",
        "quote_not_found:REQ-FUENTE-6.source_ref": "especificación incompleta",
        "Entregas del Developer que no pasan la verificación: false_claim": "entrega mal declarada",
        "FIX-7: el PO no acepta · El Arquitecto escala: la caché del servidor": "rechazo del PO",
        "FIX-7: CI en rojo: gates de entrada en pre (dev)": "CI",
        "EX-07: Contenedor terminó con 1: api_error_status=429": "cupo de Claude",
        "EX-07: Contenedor terminó con 1: ": "agente caído",
        "EX-09: Sin salida estructurada · El Arquitecto escala: el QE": "salida no válida",
    }
    assert {r: block_cause(r) for r in cases} == cases


def test_fable_is_only_for_the_second_opinion() -> None:
    """0.95.0 (COST-1): Fable se usó en el 5 % de las llamadas y se llevó el 51 % del coste (el Arquitecto que
    programa, 127 $ de 271 $). Ningún rol lo usa de entrada ni la escalera de modelos sube hasta él; solo
    el segundo QE que desempata. Se recorre todo el código, no solo los roles que había."""
    from pathlib import Path

    from factory.agents.roles import ROLES
    from factory.control_plane import rules

    assert rules.FABLE not in rules.MODEL_LADDER
    assert not [r.name for r in ROLES.values() if r.model == rules.FABLE]
    src = Path(__file__).parents[1] / "src" / "factory"
    literal = [p.name for p in src.rglob("*.py") if rules.FABLE in p.read_text() and p.name != "rules.py"]
    assert literal == [], "el nombre de Fable solo vive en rules.FABLE"
    assert ROLES["architect_fix"].model == "claude-opus-5-5"


def test_every_role_that_judges_a_figure_knows_live_data_change() -> None:
    """0.96.0 (LIVE-1): FACT-33 se bloqueó porque la spec y la prueba fijaban el dato clave «+1,7 %», y el
    INE ya daba +0,2 %. El código estaba bien. La regla está en todos los roles que escriben o juzgan una
    cifra esperada, no solo en el que falló. 0.97.0: faltaba en la aceptación del PO, que volvió a bloquear
    FACT-33; ahora se recorren todos los roles que deciden si algo cumple, no una lista a mano."""
    from pathlib import Path

    from factory.agents.roles import ROLES

    judges = {"po", "architect_fix", "architect_help"} | {
        name
        for name in ROLES
        if name.startswith(("qe_", "po_")) and name not in {"po_triage", "qe_size", "qe_gates", "qe_harness"}
    }
    prompts = Path(__file__).parents[1] / "src" / "factory" / "agents" / "prompts"
    missing = sorted(r for r in judges if "LIVE-1" not in (prompts / ROLES[r].prompt_file).read_text())
    assert missing == []


def test_every_command_help_renders() -> None:
    """0.96.0: `factory --help` se rompía por un «%» sin escapar en la ayuda de `progreso`. Se recorren
    la ayuda general y la de cada orden."""
    import argparse
    import contextlib
    import io

    from factory import cli

    parser = cli.build_parser()
    subs = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    for p in [parser, *subs.choices.values()]:
        with contextlib.redirect_stdout(io.StringIO()):
            p.format_help()


def test_nothing_in_the_queue_resets_a_copy_where_a_part_may_be_working() -> None:
    """0.99.0 (COPY-1): al llenar un hueco libre, la cola miraba si dev tenía la base común poniendo al día la
    copia 0 (sync_clone hace reset y clean). Con dos partes a la vez, borró el trabajo de FACT-39, que se
    subió vacía y empezó de cero. La cola solo pone al día la copia de la parte que va a trabajar (su
    sesión, con su número de copia); todo lo demás se pregunta a GitHub."""
    import ast
    import inspect

    from factory import cli
    from factory.integrations.github import GitHubError, GitHubGateway

    tree = ast.parse(inspect.getsource(cli.cmd_cola))
    nested = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    resets = [n for n in nested if getattr(n.func, "id", getattr(n.func, "attr", "")) == "sync_clone"]
    assert resets == [], "la cola no pone al día copias: lo hace la sesión de cada parte"

    def gh(cmd: list[str]) -> str:
        if "qa/stack.json?ref=dev" in cmd[2]:
            return "qa/stack.json"
        raise GitHubError("404")

    assert GitHubGateway("o/r", exec=gh).has_file("qa/stack.json", ref="dev")
    assert not GitHubGateway("o/r", exec=gh).has_file("qa/gates.json", ref="dev")


def test_every_role_knows_slices_do_not_cut_the_delivery() -> None:
    """0.103.0 (SCOPE-1): en FACT-42 el sobre decía `slice_id: SL-1` y la spec venía en cuatro rebanadas.
    El Developer entregó solo SL-1, el Arquitecto y el QE de triaje culparon a las pruebas «por verificar
    otras rebanadas», y la parte se bloqueó al agotar los intentos. La regla va en lo común a todos los
    roles, y se comprueba en el encargo real de cada uno."""
    from factory.agents.roles import ROLES

    missing = sorted(name for name, role in ROLES.items() if "SCOPE-1" not in role.system_prompt())
    assert missing == []


def test_no_agent_works_more_than_30_minutes_and_parts_are_small() -> None:
    """0.104.0 (TIME-1 y SMALL-1, decisión de la persona): en FACT-42 el Arquitecto pasó de 60 min en una
    parte de 7 criterios. Ningún rol tiene más de 30 min por llamada, un corte por tiempo se repite una vez
    (no tres) y el PO trocea en partes de 4 criterios como mucho."""
    from factory.agents.roles import MAX_CALL_S, ROLES
    from factory.control_plane import exception_handler, rules

    assert MAX_CALL_S <= 30 * 60
    assert {n: r.timeout_s for n, r in ROLES.items() if r.timeout_s > MAX_CALL_S} == {}
    assert rules.MAX_CRITERIA <= 4
    big = rules.triage_gate(single=True, slices=[("parte", 5, [])], open_questions=0)
    assert big.outcome == "deny" and big.rule_id == "SLICE-5"
    first = exception_handler.handle({"infra_error": True, "infra_retries": 0, "timed_out": True})
    second = exception_handler.handle({"infra_error": True, "infra_retries": 1, "timed_out": True})
    assert first.action == "retry_backoff" and (second.action, second.row_id) == ("escalate", "EX-10")
    crash = exception_handler.handle({"infra_error": True, "infra_retries": 1})  # una caída sí se repite
    assert crash.action == "retry_backoff"
