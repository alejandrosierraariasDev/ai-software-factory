"""INCR-3 (0.177.0): la CI del producto reutiliza la mutación de la última entrega en verde.

La mutación era el 94 % de la CI (77 de 82 min en FACT-82) y se hacía entera en cada entrega, aunque
FACT-81 solo cambió dos ficheros de código. Aquí se baja el informe incremental de la última CI en verde y
Stryker vuelve a probar lo que cambia y lo que no estaba detectado.

Stryker solo compara el código y las pruebas. Si cambia un ayudante o un dato de prueba, se repite también
lo que detectaron las pruebas que lo usan. Se hace entera cuando reutilizar no es fiable: si cambian las
dependencias, los tipos o la configuración, si no se puede saber qué ha cambiado, o si no hay informe. Al
pasar a producción (main) se hace siempre entera: el pipeline no llama aquí.

Se copia tal cual al producto (qa/reuse_mutation.py): solo biblioteca estándar. Nunca rompe la CI: ante
cualquier problema, mutación entera.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

INCREMENTAL = "stryker-incremental.json"
REUSABLE = frozenset({"Killed", "CompileError"})  # lo demás (vivos, sin cubrir, cortados) se vuelve a probar

# Lo que cambia el resultado de todas las pruebas sin que Stryker lo vea: mutación entera.
_FULL = re.compile(
    r"(^|/)(package(-lock)?\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|yarn\.lock|\.npmrc|\.nvmrc)$"
    r"|(^|/)(tsconfig[^/]*\.json|(vitest|vite|babel)\.config\.[^/]+)$"
    r"|\.d\.[cm]?ts$"  # los tipos deciden qué mutantes compilan
    r"|^qa/phases/"
)
_CONFIG = re.compile(r"(^|/)(vitest|vite)\.config\.[^/]+$")
_CODE = re.compile(r"\.[cm]?[jt]sx?$")
_TEST_FILE = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$")
_TESTS_DIR = re.compile(r"(^|/)(tests?|__tests__|__mocks__|fixtures)/")
_IGNORED = re.compile(r"(^|/)(e2e|playwright)/|^(qa|docs|\.github)/|\.md$")  # no entran en las unitarias
_GENERIC = frozenset({"", "src", "test", "tests", "__tests__", "__mocks__", "fixtures", "public", "data"})


def reusable(data: dict[str, Any], retest: frozenset[str] = frozenset()) -> dict[str, Any]:
    """El informe solo con los mutantes ya detectados (o que no compilan). Los que detectó una prueba de
    los ficheros `retest` se vuelven a probar."""
    again = {t["id"] for f in retest for t in data.get("testFiles", {}).get(f, {}).get("tests", [])}
    for entry in data["files"].values():
        entry["mutants"] = [
            m
            for m in entry["mutants"]
            if m.get("status") in REUSABLE and not again.intersection(m.get("killedBy") or [])
        ]
    return data


def _names(path: str) -> set[str]:
    """Cómo puede nombrar otro fichero a este: por su nombre o, si es código, al importarlo sin extensión.
    Un dato de prueba puede leerse también por su carpeta o componiendo el nombre."""
    p = Path(path)
    if _CODE.search(path):
        return {p.name, f"/{p.stem}"}
    if _TESTS_DIR.search(path):
        return {p.name, p.stem} | ({p.parent.name} - _GENERIC)
    return {p.name}


def affected_tests(changed: list[str], texts: dict[str, str]) -> tuple[frozenset[str], str | None]:
    """Pruebas cuyo resultado puede cambiar por lo que Stryker no compara (ayudantes, datos), siguiendo quién
    nombra a quién; y, si no se puede acotar, el fichero que obliga a la mutación entera."""
    tests: set[str] = set()
    for origin in changed:
        if _FULL.search(origin):
            return frozenset(), origin
        in_tests = bool(_TESTS_DIR.search(origin))
        seen_by_stryker = _TEST_FILE.search(origin) or (_CODE.search(origin) and origin.startswith("src/"))
        if _IGNORED.search(origin) or (seen_by_stryker and not in_tests) or _TEST_FILE.search(origin):
            continue
        found: set[str] = set()
        queue, seen = [origin], {origin}
        while queue:
            names = _names(queue.pop())
            for path, text in texts.items():
                if path in seen or not any(n in text for n in names):
                    continue
                if _CONFIG.search(path):  # lo cargan todas las pruebas
                    return frozenset(), origin
                seen.add(path)
                if _TEST_FILE.search(path):
                    found.add(path)
                else:
                    queue.append(path)
        if in_tests and not found:  # un ayudante que nadie nombra: no se sabe a quién afecta
            return frozenset(), origin
        tests |= found
    return frozenset(tests), None


def _test_texts() -> dict[str, str]:
    """Las pruebas, sus ayudantes y la configuración de pruebas, tal como están ahora."""
    out = {}
    for path in _run(["git", "ls-files"]).splitlines():
        relevant = _TEST_FILE.search(path) or _TESTS_DIR.search(path) or _CONFIG.search(path)
        if relevant and _CODE.search(path) and not _IGNORED.search(path):
            out[path] = Path(path).read_text(encoding="utf-8", errors="replace")
    return out


def _run(cmd: list[str]) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=300).stdout


def _changed(sha: str) -> list[str]:
    # El commit probado puede no estar en el clon (rama ya borrada): se pide; si no llega, mutación entera
    if subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True).returncode:
        _run(["git", "fetch", "-q", "origin", sha])
    return _run(["git", "diff", "--name-only", "--no-renames", sha, "HEAD"]).splitlines()


def seed(repo: str, output: Path) -> str:
    """Deja en `output` lo reutilizable de la última entrega en verde a dev. Devuelve qué se ha hecho."""
    listing = ["gh", "run", "list", "--repo", repo, "--workflow", "pipeline.yml", "--event", "pull_request"]
    listing += ["--status", "success", "--limit", "10", "--json", "databaseId,headSha,headBranch"]
    for run in json.loads(_run(listing)):
        if run["headBranch"] == "dev":  # el paso a pro deja otra evidencia (evidencia-main)
            continue
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            download = ["gh", "run", "download", str(run["databaseId"]), "--repo", repo]
            try:
                _run([*download, "--name", "evidencia-dev", "--dir", tmp])
            except subprocess.SubprocessError:
                continue  # evidencia caducada o ausente: se prueba con la anterior
            found = next(iter(sorted(Path(tmp).rglob(INCREMENTAL))), None)
            if found is None:
                continue
            retest, full = affected_tests(_changed(run["headSha"]), _test_texts())
            if full:
                return f"mutación entera: ha cambiado {full}"
            data = reusable(json.loads(found.read_text(encoding="utf-8")), retest)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(data), encoding="utf-8")
        kept = sum(len(f["mutants"]) for f in data["files"].values())
        return f"mutación reutilizada: {kept} resultados de {run['headBranch']} (CI {run['databaseId']})"
    return "mutación entera: no hay resultados anteriores"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reutiliza la mutación de la última entrega en verde")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        print(seed(args.repo, args.output))
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        args.output.unlink(missing_ok=True)
        print(f"::warning::mutación entera: no se pudo reutilizar ({type(exc).__name__}: {exc})"[:400])
    return 0


if __name__ == "__main__":
    sys.exit(main())
