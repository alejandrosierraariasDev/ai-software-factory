"""Tipos comunes de los Contract Verifiers (P0: lo que afirma un agente se comprueba)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Any


@dataclass(frozen=True)
class Violation:
    code: str
    field: str
    message: str
    declared: Any = None
    actual: Any = None


@dataclass(frozen=True)
class VerificationResult:
    violations: tuple[Violation, ...] = ()
    verified_claims: frozenset[str] = field(default_factory=frozenset)

    @property
    def ok(self) -> bool:
        return not self.violations

    def codes(self) -> set[str]:
        return {v.code for v in self.violations}


def matches_any(path: str, patterns: Sequence[str]) -> bool:
    """Como en git y en los globs habituales, `**/` vale por cero o más carpetas
    (`src/app/**/*.py` incluye `src/app/web.py`)."""
    return any(fnmatchcase(path, v) for p in patterns for v in _glob_variants(p))


def _glob_variants(pattern: str) -> set[str]:
    out = {pattern}
    while True:
        more = {v.replace("**/", "", 1) for v in out if "**/" in v} | {
            v.replace("/**", "", 1) for v in out if v.endswith("/**")
        }
        if more <= out:
            return out
        out |= more


_WS = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Normaliza espacios para comparar citas literales (no cambia mayúsculas ni palabras)."""
    return _WS.sub(" ", text).strip()


def contains_literally(haystack: str, needle: str) -> bool:
    return bool(needle.strip()) and normalize(needle) in normalize(haystack)
