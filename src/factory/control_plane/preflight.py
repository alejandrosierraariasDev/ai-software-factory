"""PRE-1 (0.56.0): prueba previa a la PR con lo que más tumba la CI.

Antes de abrir la PR, el orquestador ejecuta en una copia limpia de la rama las fases rápidas del preset
(F1: análisis estático, licencias; F2: tests unitarios, cobertura y mutación) y evalúa con las mismas reglas
que la CI las gates que esas fases miden. Si alguna no pasa, el Developer lo arregla sin esperar a la CI
(un ciclo en rojo costaba ~27 min). Si la prueba no se puede hacer (falta una herramienta, se pasa de
tiempo, la fase rompe), no decide nada: manda la CI.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from factory.quality import standalone_evaluator as ev

PHASES = ("F1", "F2")
TIMEOUT_S = 1500


def run(repo: Path, item: str, timeout_s: int = TIMEOUT_S, sha: str | None = None) -> tuple[str, ...] | None:
    """None: no se pudo hacer (decide la CI). (): en verde. Si no, las gates que fallan.
    Con `sha` (PRE-2), se prueba ese commit aunque la rama siga avanzando mientras tanto."""
    if not all((repo / p).is_file() for p in ("qa/stack.json", "qa/gates.json")):
        return None
    with tempfile.TemporaryDirectory(prefix="preflight-") as tmp:
        work = Path(tmp) / "repo"
        try:
            subprocess.run(["git", "clone", "-q", str(repo), str(work)], check=True, timeout=300)
            if sha:
                subprocess.run(["git", "-C", str(work), "checkout", "-q", sha], check=True, timeout=60)
            stacks = json.loads((work / "qa" / "stack.json").read_text(encoding="utf-8"))["stacks"]
            env = {**os.environ, "STAGE": "dev", "ITEM": item, "QA_PERF_AT_RELEASE": "1"}
            (work / "metrics").mkdir(exist_ok=True)
            for stack in stacks:
                for phase in PHASES:
                    script = work / "qa" / "phases" / stack / f"{phase}.sh"
                    if not script.is_file():
                        return None
                    done = subprocess.run(["bash", str(script)], cwd=work, env=env, timeout=timeout_s,
                                          capture_output=True, check=False)  # fmt: skip
                    if done.returncode != 0:
                        return None  # la fase misma rompe: puede ser el entorno; que lo diga la CI
            metrics = ev.load_metrics(str(p) for p in sorted((work / "metrics").glob("*.json")))
            plan = json.loads((work / "qa" / "gates.json").read_text(encoding="utf-8"))
            baseline_file = work / "qa" / "baseline.json"
            baseline = (
                json.loads(baseline_file.read_text(encoding="utf-8")) if baseline_file.is_file() else {}
            )
        except (subprocess.SubprocessError, OSError, ValueError, KeyError, SystemExit):
            return None
    return failures(plan, metrics, baseline)


def failures(plan: dict, metrics: dict[str, float], baseline: dict[str, float]) -> tuple[str, ...]:  # type: ignore[type-arg]
    """Solo cuenta lo que se ha medido: lo demás lo mide la CI."""
    out = [
        f"{r['name']}: no alcanza el umbral (valor {r['value']}, umbral {r['threshold']})"
        for r in ev.evaluate(plan, "dev", metrics)["results"]
        if r["name"] in metrics and not r["passed"]
    ]
    ratchets = ev.check_ratchets(
        plan.get("ratchets", []), baseline, metrics, plan.get("ratchet_exemptions", [])
    )
    out += [f"trinquete {r['metric']}: {r['value']} (ref. {r['baseline']})"
            for r in ratchets if r["metric"] in metrics and not r["passed"]]  # fmt: skip
    return tuple(out)
