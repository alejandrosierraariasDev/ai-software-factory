"""PRE-1 (0.56.0): prueba previa a la PR con lo que más tumba la CI.

Antes de abrir la PR, el orquestador ejecuta en una copia limpia de la rama las fases rápidas del preset
(F1: análisis estático, licencias; F2: tests unitarios, cobertura y mutación) y evalúa con las mismas reglas
que la CI las gates que esas fases miden. Si alguna no pasa, el Developer lo arregla sin esperar a la CI
(un ciclo en rojo costaba ~27 min). Si la prueba no se puede hacer (falta una herramienta, se pasa de
tiempo, la fase rompe), no decide nada: manda la CI.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from factory.quality import standalone_evaluator as ev
from factory.quality.mutation_reuse import INCREMENTAL as INCREMENTAL
from factory.quality.mutation_reuse import reusable
from factory.quality.ratchet import RATCHETS

# UI-PRE-1 (0.169.0, decisión de la persona del 27-12): F7 (pruebas de navegador de la app y accesibilidad)
# va antes que la mutación. En FACT-70, 75, 76, 77 (dos veces) y 78 un fallo de esas pruebas se supo tras una
# hora de CI; en local son unos minutos. La fase instala ella misma el navegador.
PHASES = ("F1", "F3", "F7", "F2")
OPTIONAL = frozenset({"F3", "F7"})  # si no se puede hacer (entorno, tiempo), se sigue con el resto
OPTIONAL_TIMEOUT_S = 900
# TIME-2 (0.143.0): en FACT-62, 67 y 72 la prueba previa se cortó 14 veces a los ~26 min (25 por fase): la
# mutación ya tarda ~20 min en la CI y en la nube dos partes se reparten la máquina. Cortada, decide la CI
# (~25 min más por vuelta) y un lint en rojo llegó hasta ella (FACT-67).
# PART-1 (0.145.0): con 45 min, las 11 de la vuelta del 24-12 por la tarde se cortaron igual en la mutación,
# y el PO esperaba ese corte. Las que terminan lo hacen en 15–25 min; cortada, F1 se juzga igual.
TIMEOUT_S = 1800
_FATE = {"Survived": "sobrevive", "NoCoverage": "sin prueba que lo cubra"}
MAX_DETAILS = 25  # por tipo: lo justo para arreglar sin volver a medir
_TSC = re.compile(r"^(?P<file>[^\s(]+)\((?P<line>\d+),\d+\): error (?P<msg>TS\d+: .*)$")


def _seed(cache: Path | None, work_file: Path) -> bool:
    """INCR-1 (0.162.0): deja en `work_file` los resultados guardados de la mutación, solo con los mutantes
    ya detectados (o que no compilan): los que sobrevivieron se vuelven a probar siempre, para no arrastrar
    supervivientes viejos. False si no hay nada guardado que valga."""
    saved = cache / INCREMENTAL if cache else None
    if saved is None or not saved.is_file():
        return False
    try:
        data = reusable(json.loads(saved.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    work_file.parent.mkdir(parents=True, exist_ok=True)
    work_file.write_text(json.dumps(data), encoding="utf-8")
    return True


def _save(cache: Path | None, work_file: Path) -> None:
    """Guarda los resultados de una mutación terminada para la siguiente prueba previa del producto."""
    if cache is None or not work_file.is_file():
        return
    with contextlib.suppress(OSError):
        cache.mkdir(parents=True, exist_ok=True)
        tmp = cache / f".{INCREMENTAL}.{os.getpid()}.{threading.get_ident()}"
        shutil.copyfile(work_file, tmp)
        os.replace(tmp, cache / INCREMENTAL)


def run(
    repo: Path, item: str, timeout_s: int = TIMEOUT_S, sha: str | None = None, cache: Path | None = None
) -> tuple[str, ...] | None:
    """None: no se pudo hacer (decide la CI). (): en verde. Si no, las gates que fallan.
    Con `sha` (PRE-2), se prueba ese commit aunque la rama siga avanzando mientras tanto.
    Con `cache` (INCR-1, 0.162.0), la mutación reutiliza lo ya probado del producto: en FACT-76 y FACT-77
    la mutación (40 min) no cabía en el límite, la prueba previa nunca la medía y la CI lo decía una hora
    después. La CI la reutiliza igual al entrar en dev (INCR-3, 0.177.0) y la mide entera al pasar a pro."""
    if not all((repo / p).is_file() for p in ("qa/stack.json", "qa/gates.json")):
        return None
    with tempfile.TemporaryDirectory(prefix="preflight-", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp) / "repo"
        try:
            subprocess.run(["git", "clone", "-q", str(repo), str(work)], check=True, timeout=300)
            if sha:
                subprocess.run(["git", "-C", str(work), "checkout", "-q", sha], check=True, timeout=60)
            stacks = json.loads((work / "qa" / "stack.json").read_text(encoding="utf-8"))["stacks"]
            env = {**os.environ, "STAGE": "dev", "ITEM": item, "QA_PERF_AT_RELEASE": "1"}
            incremental = Path(tmp) / INCREMENTAL
            if cache is not None:
                env["QA_STRYKER_INCREMENTAL_FILE"] = str(incremental)
                # INCR-2 (0.164.0): sin nada guardado no se alarga la espera (0.162.0 le daba 75 min y
                # con dos tareas a la vez ni así cabía: se perdían 75 min por entrega)
                _seed(cache, incremental)
            (work / "metrics").mkdir(exist_ok=True)
            logs: list[str] = []
            for stack in stacks:
                for phase in PHASES:
                    script = work / "qa" / "phases" / stack / f"{phase}.sh"
                    if phase in OPTIONAL:
                        if script.is_file() and (out := _optional(script, work, env, item)) is not None:
                            logs.append(out)
                            if found := _judge(work, logs):  # FAST-1: lo que ya falla se dice ya
                                return found
                        continue
                    if not script.is_file():
                        _skipped(item, f"falta {script.relative_to(work)}")
                        return None
                    try:
                        done = _phase(script, work, env, timeout_s)
                    except subprocess.TimeoutExpired:
                        _skipped(item, f"{phase} ({stack}) superó {timeout_s // 60} min")
                        # PART-1 (0.145.0): lo ya medido (lint, complejidad…) vale; si algo falla, se dice
                        return _judge(work, logs) or None
                    out = done.stdout.decode(errors="replace") + done.stderr.decode(errors="replace")
                    logs.append(out)
                    if done.returncode != 0:  # la fase misma rompe: puede ser el entorno; que lo diga la CI
                        tail = " | ".join(out.strip().splitlines()[-3:])[-300:]
                        _skipped(item, f"{phase} ({stack}) salió con {done.returncode}: {tail}")
                        return None
                    # FAST-1 (0.159.0): si una fase ya deja algo en rojo, se dice ya. En FACT-76 y FACT-69
                    # tres avisos de lint (F1, 2 min) esperaban ~28 min a que acabara la mutación (F2).
                    if phase != PHASES[-1] and (found := _judge(work, logs)):
                        return found
            _save(cache, incremental)
            return _judge(work, logs)
        except (subprocess.SubprocessError, OSError, ValueError, KeyError, SystemExit) as exc:
            _skipped(item, f"{type(exc).__name__}: {exc}"[:300])
            return None


def _optional(script: Path, work: Path, env: dict[str, str], item: str) -> str | None:
    """Una fase que suma pero no manda: su salida, o None si no se pudo hacer (se avisa y se sigue)."""
    try:
        done = _phase(script, work, env, OPTIONAL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        why = f"superó {OPTIONAL_TIMEOUT_S // 60} min"
    else:
        out = done.stdout.decode(errors="replace") + done.stderr.decode(errors="replace")
        if done.returncode == 0:
            return out
        why = f"salió con {done.returncode}: " + " | ".join(out.strip().splitlines()[-3:])[-300:]
    print(f"prueba previa de {item}: {script.stem} no se pudo hacer ({why}); sigue el resto",
          file=sys.stderr, flush=True)  # fmt: skip
    return None


def _phase(
    script: Path, work: Path, env: dict[str, str], timeout_s: int
) -> subprocess.CompletedProcess[bytes]:
    """Ejecuta una fase. KEEP-1 (0.146.0): al pasarse de tiempo se le pide parar (SIGTERM a todo su grupo)
    en vez de matarla: así su `trap EXIT` guarda lo ya medido (cobertura antes de la mutación) y PART-1 lo
    juzga. Si no para en 2 min, se mata."""
    proc = subprocess.Popen(["bash", str(script)], cwd=work, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=True)  # fmt: skip
    try:
        out, err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.communicate(timeout=120)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
        raise
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


def _judge(work: Path, logs: list[str]) -> tuple[str, ...]:
    """Las gates que fallan con lo medido hasta ahora (solo se juzga lo que se midió)."""
    metrics = ev.load_metrics(str(p) for p in sorted((work / "metrics").glob("*.json")))
    plan = json.loads((work / "qa" / "gates.json").read_text(encoding="utf-8"))
    plan["ratchets"] = [r.model_dump() for r in RATCHETS]  # MUT-1: los vigentes de la fábrica
    baseline_file = work / "qa" / "baseline.json"
    baseline = json.loads(baseline_file.read_text(encoding="utf-8")) if baseline_file.is_file() else {}
    found = details(work / "reports", work)
    return annotate(failures(plan, metrics, baseline), found) + unmeasured("\n".join(logs), metrics)


def _skipped(item: str, why: str) -> None:
    """TIME-2 (0.143.0): una prueba previa que no se pudo hacer dice por qué (antes fallaba en silencio)."""
    print(f"prueba previa de {item}: no se pudo hacer ({why}); decide la CI", file=sys.stderr, flush=True)
    LAST_SKIP[item] = why


LAST_SKIP: dict[str, str] = {}

DRY_RUN_FAILED = "One or more tests failed in the initial test run"
_ANSI = re.compile(r"\x1b\[[0-9;]*m|\^\[\[[0-9;]*m")


def unmeasured(log: str, metrics: dict[str, float]) -> tuple[str, ...]:
    """DRY-1 (0.129.0): en FACT-55 Stryker no pudo medir porque una prueba unitaria fallaba en su ejecución
    inicial (en su copia de trabajo; con vitest normal pasaba). La prueba previa solo cuenta lo medido y dio
    verde; la CI paró la parte («mutación sin evidencia») tras ~20 min. Si la mutación no se midió porque
    fallan pruebas en la ejecución inicial, se dice cuáles: el Developer puede arreglarlo ya."""
    if "mutation_score_global" in metrics:
        return ()
    lines = [_ANSI.sub("", line) for line in log.splitlines()]
    start = next((i for i, line in enumerate(lines) if DRY_RUN_FAILED in line), None)
    if start is None:
        return ()
    failed = []
    for line in lines[start + 1 : start + 1 + MAX_DETAILS]:
        if "ERROR Stryker" in line or "There were failed tests" in line:
            break
        if text := " ".join(line.split()):
            failed.append(text[:300])
    return (
        "mutation_score_global: sin medir — Stryker no arranca porque estas pruebas fallan en su ejecución "
        "inicial (en una copia aparte del proyecto; deben pasar también ahí): " + "; ".join(failed),
    )


def details(reports: Path, root: Path) -> dict[str, list[str]]:
    """DETAIL-1 (0.106.0): qué hay que arreglar, sacado de los informes que la prueba previa ya ha hecho.
    En FACT-43 al Arquitecto solo le llegaban las cifras («mutación 0.989, ref. 1.0») y volvía a lanzar
    Stryker para saber qué mutantes sobrevivían: agotó cuatro veces los 30 minutos. Formatos estándar:
    ESLint JSON, registro de tsc, informe de mutación (Stryker/Stryker.NET) y lcov."""
    out: dict[str, list[str]] = {"lint": [], "mutation": [], "coverage": [], "unit": [], "regression": [],
                                 "smoke": [], "integration": [], "contract": []}  # fmt: skip
    if not reports.is_dir():
        return out
    # UNIT-1 (0.127.0): qué prueba unitaria falla o es inestable (informes JSON de vitest/jest)
    with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
        out["unit"] = _unit_runs(sorted(reports.rglob("vitest-run*.json")), root)
    # INT-1 (0.179.0): y qué prueba de integración o de contrato (mismo formato, otra fase)
    for kind in ("integration", "contract"):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            out[kind] = _unit_runs(sorted(reports.rglob(f"vitest-{kind}.json")), root)
    # E2E-1 (0.140.0): qué prueba de interfaz falla (informe JSON de Playwright de la regresión y del humo)
    for f in sorted(reports.rglob("results.json")):
        kind = next((k for k in ("regression", "smoke") if k in str(f.parent.name)), "")
        if kind:
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
                out[kind] += _playwright(f)
    for path in sorted(reports.rglob("*")):
        try:
            if path.name == "eslint.json":
                out["lint"] += _eslint(path, root)
            elif path.name == "tsc.log":
                out["lint"] += _tsc(path)
            elif path.name == "mutation.json":
                out["mutation"] += _mutants(path, root)
            elif path.name == "lcov.info":
                out["coverage"] += _lcov(path, root)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue  # un informe raro no impide dar los demás
    return out


def annotate(found: tuple[str, ...], extra: dict[str, list[str]]) -> tuple[str, ...]:
    """Cada gate que falla lleva la lista concreta de su tipo (lint, mutación, cobertura)."""
    out = []
    for failure in found:
        name = failure.removeprefix("trinquete ").split(":")[0]
        kind = (
            "lint" if name == "lint_errors"
            else "unit" if name in UNIT_GATES
            else TEST_GATES.get(name) or next((k for k in ("mutation", "coverage") if k in name), "")
        )  # fmt: skip
        items = list(dict.fromkeys(extra.get(kind, [])))
        if items:
            more = f"; y {len(items) - MAX_DETAILS} más" if len(items) > MAX_DETAILS else ""
            failure += (
                " — arregla en concreto (no hace falta volver a medir): "
                + "; ".join(items[:MAX_DETAILS])
                + more
            )
        out.append(failure)
    return tuple(out)


UNIT_GATES = ("unit_test_failures", "flaky_tests")
TEST_GATES = {
    "regression_failures": "regression", "ui_smoke_failures": "smoke",  # E2E-1 (0.140.0)
    "integration_test_failures": "integration", "contract_test_failures": "contract",  # INT-1 (0.179.0)
}  # fmt: skip


def _playwright(report: Path) -> list[str]:
    """E2E-1 (0.140.0): en FACT-71 la CI dijo solo «regression_failures 5» y el Developer no supo qué
    arreglar: la parte se bloqueó. Como UNIT-1 con las unitarias, cada prueba que falla lleva su fichero, su
    nombre y el mensaje (sin colores)."""
    out: list[str] = []

    def walk(suite: dict[str, Any], path: list[str]) -> None:
        for spec in suite.get("specs", []):
            for test in spec.get("tests", []):
                for r in test.get("results", []):
                    if r.get("status") in ("failed", "timedOut", "interrupted"):
                        msg = " ".join(_ANSI.sub("", str((r.get("error") or {}).get("message", ""))).split())
                        name = " › ".join([*path, spec.get("title", "?")])
                        out.append(f"{spec.get('file', '?')} «{name}» falla: {msg[:300]}".rstrip(": "))
                        break
        for child in suite.get("suites", []):
            walk(child, [*path, child.get("title", "")] if child.get("title") != suite.get("file") else path)

    for top in json.loads(report.read_text(encoding="utf-8")).get("suites", []):
        walk(top, [])
    return list(dict.fromkeys(out))


def _unit_runs(runs: list[Path], root: Path) -> list[str]:
    """UNIT-1 (0.127.0): en FACT-55 la prueba previa dijo solo «flaky_tests 1, unit_test_failures 1» y el
    Developer no supo qué prueba arreglar: la parte se bloqueó. Igual que DETAIL-1 con lint, mutación y
    cobertura, cada prueba que falla lleva su fichero, su nombre y el mensaje; si pasa en unas ejecuciones y
    falla en otras, se dice que es inestable."""
    seen: dict[tuple[str, str], list[str]] = {}
    message: dict[tuple[str, str], str] = {}
    for run in runs:
        for suite in json.loads(run.read_text(encoding="utf-8")).get("testResults", []):
            file = _rel(suite.get("name", "?"), root)
            cases = suite.get("assertionResults", [])
            if suite.get("status") == "failed" and not any(t.get("status") == "failed" for t in cases):
                # INT-1 (0.179.0): el fichero falla antes de sus pruebas (al importar o en su preparación) y
                # todas constan como omitidas: en FACT-103 la CI lo dijo seis veces solo con la cifra
                key = (file, "el fichero entero, antes de ejecutar sus pruebas")
                seen.setdefault(key, []).append("failed")
                message.setdefault(key, " ".join(_ANSI.sub("", str(suite.get("message", ""))).split())[:300])
            for t in suite.get("assertionResults", []):
                key = (file, t.get("fullName") or t.get("title") or "?")
                seen.setdefault(key, []).append(t.get("status", ""))
                if t.get("status") == "failed" and t.get("failureMessages"):
                    message.setdefault(key, " ".join(str(t["failureMessages"][0]).split())[:200])
    out = []
    for (file, name), states in seen.items():
        failed = states.count("failed")
        if not failed:
            continue
        how = (
            f"inestable: falla en {failed} de {len(states)} ejecuciones" if failed < len(states) else "falla"
        )
        out.append(f"{file} «{name}» {how}: {message.get((file, name), '')}".rstrip(": "))
    return out


def _rel(file: str, root: Path) -> str:
    try:
        return str(Path(file).resolve().relative_to(root.resolve()))
    except ValueError:
        return file


def _eslint(path: Path, root: Path) -> list[str]:
    return [
        f"{_rel(f['filePath'], root)}:{m.get('line', '?')} {m.get('ruleId') or 'eslint'}: {m['message']}"
        for f in json.loads(path.read_text(encoding="utf-8"))
        for m in f.get("messages", [])
    ]


def _tsc(path: Path) -> list[str]:
    return [
        f"{m['file']}:{m['line']} {m['msg']}"
        for line in path.read_text(encoding="utf-8").splitlines()
        if (m := _TSC.match(line.strip()))
    ]


def _mutants(path: Path, root: Path) -> list[str]:
    files = json.loads(path.read_text(encoding="utf-8"))["files"]
    return [
        f"{_rel(name, root)}:{m['location']['start']['line']} mutante {m['mutatorName']} "
        f"«{m.get('replacement', '')}» {_FATE[m['status']]}"
        for name, data in files.items()
        for m in data.get("mutants", [])
        if m.get("status") in _FATE
    ]


def _lcov(path: Path, root: Path) -> list[str]:
    out, current = [], ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("SF:"):
            current = _rel(line[3:], root)
        elif line.startswith("BRDA:"):
            parts = line[5:].split(",")
            if len(parts) == 4 and parts[3] in ("0", "-"):
                out.append(f"{current}:{parts[0]} rama sin probar")
    return out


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
