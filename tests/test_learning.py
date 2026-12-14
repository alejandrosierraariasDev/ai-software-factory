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
