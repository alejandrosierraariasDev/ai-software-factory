"""Lectura de la realidad desde git: lo que de verdad cambió entre dos commits."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

_STATUS = {"A": "add", "M": "modify", "D": "delete", "T": "modify"}


class GitError(RuntimeError):
    pass


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace", check=False
    )
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip() or f"git {' '.join(args)} falló")
    return proc.stdout


def rev_parse(repo: Path, ref: str) -> str:
    return _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()


def changed_files(repo: Path, base: str, head: str) -> dict[str, str]:
    """{ruta: add|modify|delete}. Los renombrados cuentan como delete + add."""
    out = _git(repo, "diff", "--no-renames", "--name-status", base, head)
    result: dict[str, str] = {}
    for line in out.splitlines():
        status, _, path = line.partition("\t")
        result[path] = _STATUS.get(status[:1], "modify")
    return result


@dataclass(frozen=True)
class FileLines:
    added: tuple[str, ...]
    removed: tuple[str, ...]


def changed_lines(repo: Path, base: str, head: str) -> dict[str, FileLines]:
    """Líneas añadidas y quitadas por fichero."""
    out = _git(repo, "diff", "--no-renames", "-U0", base, head)
    files: dict[str, tuple[list[str], list[str]]] = {}
    current: str | None = None
    for line in out.splitlines():
        if line.startswith("+++ "):
            target = line[4:]
            current = target[2:] if target.startswith("b/") else None
            if current is not None:
                files.setdefault(current, ([], []))
        elif line.startswith("--- "):
            source = line[4:]
            if source.startswith("a/"):
                current = source[2:]
                files.setdefault(current, ([], []))
        elif current is not None and line.startswith("+") and not line.startswith("+++"):
            files[current][0].append(line[1:])
        elif current is not None and line.startswith("-") and not line.startswith("---"):
            files[current][1].append(line[1:])
    return {p: FileLines(tuple(a), tuple(r)) for p, (a, r) in files.items()}


def show(repo: Path, commit: str, path: str) -> str | None:
    """Contenido de un fichero en un commit; None si allí no existe."""
    try:
        return _git(repo, "show", f"{commit}:{path}")
    except GitError:
        return None
