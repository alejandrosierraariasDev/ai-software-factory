#!/usr/bin/env python3
"""Evaluador de quality gates SIN dependencias (solo biblioteca estándar).

Se copia tal cual al repositorio de cada producto (qa/evaluate_gates.py) para que la CI aplique
exactamente las mismas reglas que la fábrica. Un test de la fábrica comprueba que ambos coinciden.

Uso:
  python qa/evaluate_gates.py --plan qa/gates.json --stage dev \
      --metrics metrics/*.json [--baseline qa/baseline.json]

Reglas:
- Una métrica sin medir es un fallo (ausencia de evidencia no es éxito).
- Un plan por debajo del suelo es un fallo (el suelo viaja dentro de gates.json).
- Trinquetes: la mutación y la cobertura globales nunca bajan; el rendimiento no empeora más de un 5 %.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterable, Mapping
from typing import Any

EXIT_OK, EXIT_FAIL, EXIT_STOP_THE_LINE = 0, 1, 3
# EARLY-1 (0.178.0): lo ya medido suspende. Código propio, para no confundirlo con un error del evaluador.
EXIT_CUT = 4
# GATE-3 (0.38.0): por debajo de este p95 (ms) los cambios relativos de latencia son ruido de medida.
LATENCY_NOISE_MS = 50.0
RELATIVE_LATENCY = {"soak_degradation_ratio": "load_p95_ms", "perf_regression_ratio": "load_p95_ms"}
# REL-2 (0.56.0): el rendimiento (fase F6) se mide una vez por historia completa, al pasar a pro; en la
# entrada en pre de cada subtarea (--perf-at-release) no se exige. Costaba 17,5 de los 22 min de la CI.
PERF_METRICS = frozenset({
    "load_p95_ms", "load_error_rate", "perf_regression_ratio", "stress_error_rate", "spike_p95_ms",
    "lighthouse_performance_score", "soak_degradation_ratio", "soak_memory_growth_ratio",
})  # fmt: skip


def within_noise(name: str, value: float, metrics: Mapping[str, float]) -> bool:
    """Un empeoramiento relativo de la latencia solo cuenta si la latencia empeorada deja de ser rápida."""
    base = metrics.get(RELATIVE_LATENCY.get(name, ""))
    return base is not None and base * (1 + max(value, 0.0)) <= LATENCY_NOISE_MS


def passes(direction: str, threshold: float, value: float) -> bool:
    return value >= threshold if direction == "min" else value <= threshold


def stricter(direction: str, a: float, b: float) -> bool:
    """¿a es más estricto que b?"""
    return a > b if direction == "min" else a < b


def stage_gates(plan: Mapping[str, Any], stage: str) -> list[Mapping[str, Any]]:
    wanted = {"dev"} if stage == "dev" else {"dev", "main"}
    return [g for g in plan["gates"] if g["stage"] in wanted]


def below_floor(plan: Mapping[str, Any]) -> list[str]:
    have = {g["name"]: g for g in plan["gates"]}
    exempt = set(plan.get("exemptions", []))
    out = []
    for f in plan.get("floor", []):
        if f["name"] in exempt:
            continue
        g = have.get(f["name"])
        if g is None:
            out.append(f"{f['name']}: falta")
        elif g["direction"] != f["direction"] or stricter(f["direction"], f["threshold"], g["threshold"]):
            out.append(f"{f['name']}: más laxa que el suelo")
        elif g["stage"] == "main" and f["stage"] == "dev":
            out.append(f"{f['name']}: se exige más tarde que en el suelo")
    return out


def evaluate(plan: Mapping[str, Any], stage: str, metrics: Mapping[str, float]) -> dict[str, Any]:
    results = []
    for g in sorted(stage_gates(plan, stage), key=lambda x: (x["category"], x["name"])):
        value = metrics.get(g["name"])
        ok = value is not None and passes(g["direction"], g["threshold"], value)
        reason = "" if ok else ("sin evidencia" if value is None else "no alcanza el umbral")
        if not ok and value is not None and within_noise(g["name"], value, metrics):
            ok, reason = True, f"dentro del ruido de medida (p95 < {LATENCY_NOISE_MS:g} ms)"
        results.append(
            {"name": g["name"], "category": g["category"], "threshold": g["threshold"],
             "direction": g["direction"], "value": value, "passed": ok, "reason": reason}
        )  # fmt: skip
    floor_issues = below_floor(plan)
    for issue in floor_issues:
        results.append({"name": f"suelo:{issue.split(':')[0]}", "category": "integrity", "threshold": 0,
                        "direction": "max", "value": None, "passed": False, "reason": issue})  # fmt: skip
    return {"stage": stage, "passed": all(r["passed"] for r in results), "results": results}


def check_ratchets(
    ratchets: Iterable[Mapping[str, Any]], baseline: Mapping[str, float], metrics: Mapping[str, float],
    exempt: Iterable[str] = (),
) -> list[dict[str, Any]]:  # fmt: skip
    skip = set(exempt)
    out = []
    for r in ratchets:
        if r["metric"] in skip:
            continue
        base, value = baseline.get(r.get("baseline_key") or r["metric"]), metrics.get(r["metric"])
        measured = base is not None and value is not None  # solo una regresión MEDIDA para la línea
        if base is None:
            ok = value is not None
        elif value is None:
            ok = False
        else:
            limit = base * (1 - r["tolerance"]) if r["direction"] == "min" else base * (1 + r["tolerance"])
            ok = value >= limit if r["direction"] == "min" else value <= limit
            ok = ok or (r["metric"] == "load_p95_ms" and value <= LATENCY_NOISE_MS)  # GATE-3
        out.append({"metric": r["metric"], "baseline": base, "value": value, "passed": ok,
                    "stops_the_line": bool(r.get("stops_the_line")) and measured and not ok})  # fmt: skip
    return out


def with_evidence(
    plan: Mapping[str, Any], metrics: Mapping[str, float], evidence: Mapping[str, float]
) -> dict[str, float]:
    """Suma lo que solo mide la fábrica (negocio e integridad). Lo técnico de la evidencia es un respaldo que
    una fase posterior puede medir de verdad: no se juzga antes de tiempo."""
    own = {g["name"] for g in plan["gates"] if g.get("category") in ("business", "integrity")}
    return {**{k: float(v) for k, v in evidence.items() if k in own}, **metrics}


def already_failing(
    plan: Mapping[str, Any], stage: str, metrics: Mapping[str, float], baseline: Mapping[str, float]
) -> dict[str, Any] | None:
    """EARLY-1: informe con lo MEDIDO que ya suspende, o None. Nunca aprueba nada: lo que falta por medir ni
    cuenta como fallo ni como éxito, y sin suspensos se sigue con todas las fases y la evaluación completa."""
    results = [r for r in evaluate(plan, stage, metrics)["results"] if r["name"] in metrics]
    ratchets = [
        r
        for r in check_ratchets(
            plan.get("ratchets", []), baseline, metrics, plan.get("ratchet_exemptions", [])
        )
        if r["metric"] in metrics
    ]
    if all(r["passed"] for r in [*results, *ratchets]):
        return None
    return {"stage": stage, "passed": False, "partial": True, "results": results, "ratchets": ratchets}


def load_metrics(paths: Iterable[str]) -> dict[str, float]:
    merged: dict[str, float] = {}
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            for k, v in json.load(fh).items():
                if k in merged and merged[k] != v:
                    raise SystemExit(f"Métrica {k} con valores distintos en varios ficheros")
                merged[k] = float(v)
    return merged


def _print(result: Mapping[str, Any]) -> None:
    for r in result["results"]:
        print(f"{'OK ' if r['passed'] else 'MAL'} [{r['category']}] {r['name']}: {r['value']} "
              f"({'≥' if r['direction'] == 'min' else '≤'} {r['threshold']}) {r['reason']}")  # fmt: skip
    for r in result["ratchets"]:
        print(
            f"{'OK ' if r['passed'] else 'MAL'} [trinquete] {r['metric']}: {r['value']} "
            f"(ref. {r['baseline']})"
        )


def _write(report: str | None, result: Mapping[str, Any]) -> None:
    if not report:
        return
    os.makedirs(os.path.dirname(report) or ".", exist_ok=True)
    with open(report, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evalúa las quality gates de la fábrica")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--stage", choices=["dev", "main"])
    ap.add_argument("--check-plan", action="store_true", help="Solo comprueba que el plan no baja del suelo")
    ap.add_argument("--metrics", nargs="*", default=[])
    ap.add_argument("--baseline")
    ap.add_argument("--report", help="Escribe el resultado en JSON")
    ap.add_argument("--perf-at-release", action="store_true",
                    help="En dev, el rendimiento se deja para el paso a pro (REL-2)")  # fmt: skip
    ap.add_argument("--partial", action="store_true",
                    help="Solo juzga lo ya medido: 4 si algo suspende, 0 si hay que seguir")  # fmt: skip
    ap.add_argument("--evidence", help="Con --partial: evidencia de la fábrica (qa/evidence)")
    a = ap.parse_args(argv)
    with open(a.plan, encoding="utf-8") as fh:
        plan = json.load(fh)
    if a.check_plan:
        issues = below_floor(plan)
        for i in issues:
            print(f"MAL [suelo] {i}")
        return EXIT_FAIL if issues else EXIT_OK
    if a.stage is None:
        ap.error("--stage es obligatorio salvo con --check-plan")
    metrics = load_metrics(a.metrics)
    if a.perf_at_release and a.stage == "dev":
        gates = [g for g in plan["gates"] if g["name"] not in PERF_METRICS]
        ratchets = [r for r in plan.get("ratchets", []) if r["metric"] not in PERF_METRICS]
        # 0.65.0: también el suelo, o «falta» la gate que se acaba de quitar (FACT-11 en rojo sin remedio)
        floor = [f for f in plan.get("floor", []) if f["name"] not in PERF_METRICS]
        plan = {**plan, "gates": gates, "ratchets": ratchets, "floor": floor}
        print("El rendimiento se mide al pasar la historia completa a pro (REL-2).")
    baseline: dict[str, float] = {}
    if a.baseline:
        try:
            with open(a.baseline, encoding="utf-8") as fh:
                baseline = json.load(fh)
        except FileNotFoundError:
            baseline = {}
    if a.partial:
        if a.evidence:
            with open(a.evidence, encoding="utf-8") as fh:
                metrics = with_evidence(plan, metrics, json.load(fh))
        cut = already_failing(plan, a.stage, metrics, baseline)
        if cut is None:
            return EXIT_OK
        _print(cut)
        _write(a.report, cut)
        return EXIT_CUT
    result = evaluate(plan, a.stage, metrics)
    ratchets = check_ratchets(plan.get("ratchets", []), baseline, metrics, plan.get("ratchet_exemptions", []))
    result["ratchets"] = ratchets
    stop = any(r["stops_the_line"] for r in ratchets)
    ok = result["passed"] and all(r["passed"] for r in ratchets)
    _print(result)
    _write(a.report, result)
    if stop:
        print("PARADA DE LÍNEA: el rendimiento empeora más de lo permitido. Se avisa al Architect.")
        return EXIT_STOP_THE_LINE
    return EXIT_OK if ok else EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
