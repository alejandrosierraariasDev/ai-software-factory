"""Harness del QE: ejecuta los tests ocultos y produce las cifras de la evidencia (provenance: harness).

El LLM nunca calcula resultados (POL-019): solo los lee y añade su juicio.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from factory.contracts.models import QualityStrategy, TestResult

_ORDER = {"error": 3, "failed": 2, "skipped": 1, "passed": 0}


def tc_key(tc_id: str) -> str:
    return tc_id.replace("-", "_").lower()


def test_functions(files: dict[str, str]) -> dict[str, str]:
    """KEEP-1 (0.113.0): «fichero::función» → código normalizado de cada prueba Python (también en clases)."""
    import ast

    out: dict[str, str] = {}
    for path, content in files.items():
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test"):
                out[f"{path}::{node.name}"] = ast.unparse(node)
    return out


def run_hidden_tests(
    repo: Path,
    hidden_dir: Path,
    strategy: QualityStrategy,
    *,
    python: str = sys.executable,
    timeout_s: int = 900,
) -> list[TestResult]:
    """Ejecuta pytest sobre el directorio oculto contra el código del repositorio."""
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "junit.xml"
        env = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": os.pathsep.join([str(repo / "src"), str(repo)]),
        }
        subprocess.run(
            [
                python,
                "-m",
                "pytest",
                str(hidden_dir),
                "-q",
                "-p",
                "no:cacheprovider",
                "--rootdir",
                str(hidden_dir),
                f"--junitxml={report}",
            ],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
        cases = parse_junit(report) if report.exists() else {}
    return map_to_test_cases(cases, strategy)


def parse_junit(path: Path) -> dict[str, str]:
    """{nombre del test: outcome}. Vale para pytest, Vitest, Surefire, Gradle y cualquier informe JUnit."""
    out: dict[str, str] = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        name = case.get("name", "")
        if case.find("failure") is not None:
            outcome = "failed"
        elif case.find("error") is not None:
            outcome = "error"
        elif case.find("skipped") is not None:
            outcome = "skipped"
        else:
            outcome = "passed"
        out[name] = _worst(out.get(name), outcome)
    return out


def parse_trx(path: Path) -> dict[str, str]:
    """{nombre del test: outcome} de un informe TRX de `dotnet test`."""
    out: dict[str, str] = {}
    for el in ET.parse(path).getroot().iter():
        if el.tag.rsplit("}", 1)[-1] != "UnitTestResult":
            continue
        raw = (el.get("outcome") or "").lower()
        outcome = {"passed": "passed", "failed": "failed", "notexecuted": "skipped"}.get(raw, "error")
        name = (el.get("testName") or "").rsplit(".", 1)[-1]
        out[name] = _worst(out.get(name), outcome)
    return out


def _worst(a: str | None, b: str) -> str:
    return b if a is None else max(a, b, key=lambda o: _ORDER[o])


DETAIL_LIMIT = 1500


def junit_messages(path: Path) -> dict[str, str]:
    """{nombre del test: mensaje de su fallo o error} de un informe JUnit (recortado)."""
    out: dict[str, str] = {}
    for case in ET.parse(path).getroot().iter("testcase"):
        bad = case.find("failure")
        if bad is None:
            bad = case.find("error")
        if bad is not None:
            text = f"{bad.get('message') or ''}\n{(bad.text or '').strip()}".strip()
            out[case.get("name", "")] = text[-DETAIL_LIMIT:]
    return out


def map_to_test_cases(
    cases: dict[str, str], strategy: QualityStrategy, details: dict[str, str] | None = None
) -> list[TestResult]:
    """Agrupa tests por TC (el nombre contiene el ID). Un TC sin tests no aparece (cuenta como no probado)."""
    results: list[TestResult] = []
    for tc in strategy.payload.test_cases:
        pattern = re.compile(rf"(?:^|[_\s.]){re.escape(tc_key(tc.id))}(?:[_\s(\[]|$)")
        names = [name for name in cases if pattern.search(name.lower())]
        if names:
            worst = max((cases[n] for n in names), key=lambda o: _ORDER[o])
            detail = next((details[n] for n in names if details and n in details), None)
            results.append(TestResult(test_id=tc.id, outcome=worst, detail=detail))
    return results


def restore_functions(new: str, old: str, names: set[str]) -> str:
    """KEEP-2 (0.116.0): devuelve `new` con las funciones de prueba `names` tal como estaban en `old`
    (sustituidas en su sitio o, si se quitaron, añadidas al final). Solo funciones de primer nivel."""
    import ast

    try:
        old_tree, new_tree = ast.parse(old), ast.parse(new)
    except SyntaxError:
        return new
    kinds = ast.FunctionDef | ast.AsyncFunctionDef
    old_src = {
        n.name: "\n".join(old.splitlines()[_first_line(n) - 1 : n.end_lineno])
        for n in old_tree.body if isinstance(n, kinds) and n.name in names
    }  # fmt: skip
    lines = new.splitlines()
    present = [n for n in new_tree.body if isinstance(n, kinds) and n.name in old_src]
    for n in sorted(present, key=lambda x: x.lineno, reverse=True):
        lines[_first_line(n) - 1 : n.end_lineno] = old_src[n.name].splitlines()
    missing = [name for name in old_src if name not in {n.name for n in present}]
    out = "\n".join(lines)
    for name in missing:
        out = out.rstrip("\n") + "\n\n\n" + old_src[name]
    return out + ("\n" if not out.endswith("\n") else "")


def _first_line(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    return min([node.lineno, *(d.lineno for d in node.decorator_list)])
