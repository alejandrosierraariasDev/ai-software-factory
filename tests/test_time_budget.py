"""0.73.0 (TIME-1): una vuelta no empieza una llamada a un agente que GitHub cortaría a mitad."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from factory.agents.runner import (
    AgentCall,
    AgentResult,
    DeadlineRunner,
    FakeRunner,
    TimeBudgetReached,
    UsageLimitReached,
)


class _Out(BaseModel):
    ok: bool = True


def _call(timeout_s: int) -> AgentCall:
    return AgentCall(
        role="developer", model="m", effort="low", prompt="p", output_model=_Out, timeout_s=timeout_s
    )


def test_a_call_that_could_outlast_the_run_is_not_started() -> None:
    inner = FakeRunner({"developer": [_Out(), _Out()]})
    now = 1000.0
    runner = DeadlineRunner(inner, deadline=now + 3600, clock=lambda: now)
    assert isinstance(runner.run(_call(1800)), AgentResult)  # cabe: 30 min de 60
    with pytest.raises(TimeBudgetReached) as stop:
        runner.run(_call(3601))  # el Arquitecto puede tardar 1 h: no cabe
    assert isinstance(stop.value, UsageLimitReached)  # se trata como la pausa por cupo: todo queda guardado
    assert len(inner.calls) == 1
