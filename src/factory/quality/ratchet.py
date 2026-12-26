"""Trinquetes: métricas que nunca pueden empeorar respecto a la referencia de `dev`.

- La cobertura global nunca baja (tolerancia 0). La mutación global puede bajar como mucho un 1 % de su
  mejor marca (MUT-1, 0.111.0, decisión de la persona): con 0, FACT-43 y FACT-54 se atascaban por mutantes
  sin importancia («""», «"Stryker was here!"»). Lo nuevo sigue necesitando el 90 % (gate).
- El rendimiento (k6, carga esperada) no puede empeorar más de un 5 %; si empeora, se para la línea:
  se congela `dev` del producto y se avisa al Architect hasta que vuelva a verde.
- La referencia guarda siempre la MEJOR medida aceptada (no se va degradando poco a poco).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict

from factory.quality.standalone_evaluator import LATENCY_NOISE_MS

Direction = Literal["min", "max"]


class Ratchet(BaseModel):
    model_config = ConfigDict(frozen=True)

    metric: str
    direction: Direction  # min: más alto es mejor · max: más bajo es mejor
    tolerance: float  # empeoramiento relativo permitido
    stops_the_line: bool = False
    baseline_key: str | None = None  # con qué referencia se compara; por defecto, la de su métrica


MUTATION_TOLERANCE = 0.01  # MUT-1 (0.111.0): de 1.0 a 0.99 como mucho; la referencia sigue siendo la mejor

# FOUND-1 (0.169.0, decisión de la persona del 27-12): cada tarea deja la mutación global al menos como la
# encontró. Con solo el 1 % de la mejor marca, FACT-74 gastó toda la holgura (de 1,0 a 0,990) y FACT-70 y
# FACT-75 pagaron por rozar un borde que no habían movido. La referencia «como se encontró» empieza en la
# primera entrega medida tras el cambio y solo sube; el margen es el ruido de medida (unos dos mutantes).
AS_FOUND = "mutation_score_global_as_found"
AS_FOUND_NOISE = 0.0005

RATCHETS: tuple[Ratchet, ...] = (
    Ratchet(metric="mutation_score_global", direction="min", tolerance=MUTATION_TOLERANCE),
    Ratchet(metric="mutation_score_global", direction="min", tolerance=AS_FOUND_NOISE, baseline_key=AS_FOUND),
    Ratchet(metric="line_coverage_global", direction="min", tolerance=0.0),
    Ratchet(metric="branch_coverage_global", direction="min", tolerance=0.0),
    Ratchet(metric="load_p95_ms", direction="max", tolerance=0.05, stops_the_line=True),
    Ratchet(metric="load_error_rate", direction="max", tolerance=0.05, stops_the_line=True),
)


class RatchetResult(BaseModel):
    metric: str
    baseline: float | None
    value: float | None
    passed: bool
    stops_the_line: bool
    reason: str = ""


def _limit(r: Ratchet, base: float) -> float:
    return base * (1 - r.tolerance) if r.direction == "min" else base * (1 + r.tolerance)


def check(
    baseline: Mapping[str, float], metrics: Mapping[str, float], *, exempt: frozenset[str] = frozenset()
) -> list[RatchetResult]:
    """`exempt`: métricas que el stack no puede medir de forma fiable (excepción aprobada por una persona)."""
    out = []
    for r in RATCHETS:
        if r.metric in exempt:
            continue
        base, value = baseline.get(r.baseline_key or r.metric), metrics.get(r.metric)
        measured = base is not None and value is not None  # solo una regresión MEDIDA para la línea
        if base is None:  # primera medida: fija la referencia
            ok, reason = value is not None, "" if value is not None else "sin evidencia"
        elif value is None:
            ok, reason = False, "sin evidencia"
        else:
            limit = _limit(r, base)
            ok = value >= limit if r.direction == "min" else value <= limit
            ok = ok or (r.metric == "load_p95_ms" and value <= LATENCY_NOISE_MS)  # GATE-3: ruido
            reason = "" if ok else f"empeora: {value} frente a referencia {base} (límite {limit:g})"
        out.append(
            RatchetResult(
                metric=r.metric,
                baseline=base,
                value=value,
                passed=ok,
                stops_the_line=r.stops_the_line and measured and not ok,
                reason=reason,
            )
        )
    return out


def updated_baseline(baseline: Mapping[str, float], metrics: Mapping[str, float]) -> dict[str, float]:
    """Tras un merge aceptado en dev: la referencia pasa a ser la mejor medida conocida."""
    new = dict(baseline)
    for r in RATCHETS:
        value = metrics.get(r.metric)
        if value is None:
            continue
        key = r.baseline_key or r.metric
        base = new.get(key)
        if base is None or (value > base if r.direction == "min" else value < base):
            new[key] = value
    return new
