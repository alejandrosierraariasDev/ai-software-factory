"""Verificador de C09 (entrega del Developer): sus afirmaciones contra `git diff`.

Ver control-plane/contract-verifiers.md. Cualquier omisión es un `false_claim`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from factory.contracts.models import ImplementationSubmission
from factory.control_plane.verifiers import git
from factory.control_plane.verifiers.common import VerificationResult, Violation, matches_any

DEFAULT_FORBIDDEN: tuple[str, ...] = (
    "tests/acceptance/*",
    "qa/*",
    "specifications/*",
    "policies/*",
    ".github/*",
)
LOCAL_ONLY_EXAMPLE = ".env.example"  # la plantilla sin secretos es lo único `.env*` que se sube


def is_local_env(path: str) -> bool:
    """`.env` y `.env.*` (salvo la plantilla) se editan en local y nunca se suben al repositorio."""
    name = path.rsplit("/", 1)[-1]
    return (name == ".env" or name.startswith(".env.")) and name != LOCAL_ONLY_EXAMPLE


DEPENDENCY_FILES: tuple[str, ...] = ("pyproject.toml", "requirements*.txt", "package.json")

_SKIP = re.compile(r"(pytest\.mark\.(skip|xfail)|pytest\.skip\(|unittest\.skip|@skip\b|\.skip\()")
_ASSERT = re.compile(r"^\s*(assert\b|self\.assert|expect\()")
_TEST_FILE = re.compile(r"(^|/)(tests?/|test_[^/]*\.py$|[^/]*_test\.py$)")


def is_test_file(path: str) -> bool:
    return bool(_TEST_FILE.search(path))


def verify_submission(
    sub: ImplementationSubmission,
    repo: Path,
    *,
    allowed_paths: Sequence[str] = (),
    forbidden_paths: Sequence[str] = DEFAULT_FORBIDDEN,
    dependency_allowlist: Sequence[str] | None = None,
) -> VerificationResult:
    p = sub.payload
    v: list[Violation] = []
    verified: set[str] = set()

    try:
        head = git.rev_parse(repo, p.commit_sha)
        git.rev_parse(repo, p.base_sha)
    except git.GitError as exc:
        return VerificationResult((Violation("unknown_commit", "commit_sha", str(exc), p.commit_sha),))
    if not head.startswith(p.commit_sha) and p.commit_sha != head:
        v.append(
            Violation("sha_mismatch", "commit_sha", "El SHA declarado no es el real", p.commit_sha, head)
        )

    real = git.changed_files(repo, p.base_sha, p.commit_sha)
    declared = {f.path: f.change for f in p.files_changed}

    # 1. files_changed == git diff
    if declared == real:
        verified.add("payload.files_changed")
    else:
        undeclared = sorted(set(real) - set(declared))
        phantom = sorted(set(declared) - set(real))
        wrong = sorted(k for k in set(real) & set(declared) if real[k] != declared[k])
        v.append(
            Violation(
                "false_claim",
                "files_changed",
                f"No coincide con git diff (sin declarar: {undeclared}; inexistentes: {phantom}; "
                f"tipo erróneo: {wrong})",
                declared,
                real,
            )
        )

    # 2. rutas prohibidas y fuera de la tarea
    for path in real:
        if is_local_env(path):
            v.append(
                Violation(
                    "forbidden_path", "files_changed",
                    f"Sube {path}: los .env se quedan en local (solo se sube {LOCAL_ONLY_EXAMPLE})",
                    actual=path,
                )
            )  # fmt: skip
        elif matches_any(path, forbidden_paths):
            v.append(
                Violation("forbidden_path", "files_changed", f"Toca una ruta prohibida: {path}", actual=path)
            )
        elif allowed_paths and not matches_any(path, allowed_paths) and not is_test_file(path):
            v.append(
                Violation(
                    "outside_task", "files_changed", f"Fuera de los ficheros de su tarea: {path}", actual=path
                )
            )

    # 3. tests desactivados o debilitados sin declarar
    lines = git.changed_lines(repo, p.base_sha, p.commit_sha)
    touched = {t.test.split("::")[0] for t in p.tests_skipped_or_modified}
    suspicious: list[str] = []
    for path, fl in lines.items():
        if not is_test_file(path):
            continue
        adds_skip = any(_SKIP.search(line) for line in fl.added)
        removes_assert = sum(bool(_ASSERT.match(x)) for x in fl.removed) > sum(
            bool(_ASSERT.match(x)) for x in fl.added
        )
        deleted = real.get(path) == "delete"
        if (adds_skip or removes_assert or deleted) and path not in touched:
            suspicious.append(path)
    if suspicious:
        v.append(
            Violation(
                "false_claim",
                "tests_skipped_or_modified",
                f"Tests desactivados, debilitados o borrados sin declarar: {suspicious}",
                sorted(touched),
                suspicious,
            )
        )
    else:
        verified.add("payload.tests_skipped_or_modified")

    # 4. dependencias
    dep_lines = [
        line.strip()
        for path, fl in lines.items()
        if matches_any(path.rsplit("/", 1)[-1], DEPENDENCY_FILES)
        for line in fl.added
        if line.strip()
    ]
    undeclared_deps = [d for d in dep_lines if not any(name in d for name in p.dependencies_added)]
    looks_like_dep = [
        d for d in undeclared_deps if re.match(r'^["\']?[A-Za-z0-9_.\-]+\s*([<>=~!^]|["\'],?$)', d)
    ]
    if looks_like_dep:
        v.append(
            Violation(
                "false_claim",
                "dependencies_added",
                f"Dependencias sin declarar: {looks_like_dep}",
                p.dependencies_added,
                looks_like_dep,
            )
        )
    else:
        verified.add("payload.dependencies_added")
    if dependency_allowlist is not None:
        for dep in p.dependencies_added:
            if dep not in dependency_allowlist:
                v.append(
                    Violation(
                        "dependency_not_allowed",
                        "dependencies_added",
                        f"Dependencia fuera de la lista aprobada: {dep}",
                        actual=dep,
                    )
                )

    return VerificationResult(tuple(v), frozenset(verified))
