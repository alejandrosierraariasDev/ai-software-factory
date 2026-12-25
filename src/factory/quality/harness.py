"""Harness del QE: ejecuta los tests ocultos y produce las cifras de la evidencia (provenance: harness).

El LLM nunca calcula resultados (POL-019): solo los lee y añade su juicio.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import symtable
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Mapping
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
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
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


def _module_names(content: str) -> set[str]:
    try:
        top = symtable.symtable(content, "m.py", "exec")
    except SyntaxError:
        return set()
    return {s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()}


def _star_names(
    content: str, siblings: Mapping[str, str], seen: frozenset[str] = frozenset()
) -> set[str] | None:
    """STAR-1 (0.154.0): lo que traen los `from X import *` de un fichero, si X es otro fichero de las mismas
    pruebas. None si alguno no se puede resolver (un módulo de fuera): entonces no se sabe."""
    stems = {Path(k).with_suffix("").as_posix().replace("/", "."): v for k, v in siblings.items()}
    stems |= {Path(k).stem: v for k, v in siblings.items()}
    names: set[str] = set()
    for node in ast.walk(ast.parse(content)):
        if not isinstance(node, ast.ImportFrom) or not any(a.name == "*" for a in node.names):
            continue
        mod = (node.module or "").lstrip(".")
        if mod not in stems or mod in seen:
            return None
        inner = _star_names(stems[mod], siblings, seen | {mod})
        if inner is None:
            return None
        names |= {n for n in _module_names(stems[mod]) | inner if not n.startswith("_")}
    return names


def undefined_names(content: str, siblings: Mapping[str, str] | None = None) -> list[str]:
    """UNDEF-1 (0.118.0): nombres que una prueba Python usa sin definirlos ni importarlos en su fichero
    (en FACT-55 la corrección del QE llamaba a `settle_baseline` y `reset_double`, que no existían, y
    ninguna prueba llegó a mirar la app). STAR-1 (0.154.0): un `import *` de otro fichero de las mismas
    pruebas (`siblings`, ruta → contenido) se resuelve; uno de fuera no se puede saber: no se comprueba."""
    import builtins

    try:
        top = symtable.symtable(content, "prueba.py", "exec")
    except SyntaxError:
        return []
    star = _star_names(content, siblings or {})
    if star is None:
        return []
    defined = {
        s.get_name() for s in top.get_symbols() if s.is_assigned() or s.is_imported() or s.is_namespace()
    }
    known = defined | star | set(dir(builtins)) | {"__file__", "__name__", "__builtins__"}
    missing: set[str] = set()

    def declared(table: symtable.SymbolTable) -> set[str]:  # `global X` y X = … dentro de una función
        names = {x.get_name() for x in table.get_symbols() if x.is_declared_global() and x.is_assigned()}
        return names.union(*(declared(c) for c in table.get_children()))

    known |= declared(top)

    def walk(table: symtable.SymbolTable) -> None:
        for sym in table.get_symbols():
            free = sym.is_referenced() and sym.is_global() and not sym.is_declared_global()
            if free and sym.get_name() not in known:
                missing.add(sym.get_name())
        for child in table.get_children():
            walk(child)

    for sym in top.get_symbols():
        if (
            sym.is_referenced()
            and not (sym.is_assigned() or sym.is_imported())
            and sym.get_name() not in known
        ):
            missing.add(sym.get_name())
    for child in top.get_children():
        walk(child)
    return sorted(missing)
