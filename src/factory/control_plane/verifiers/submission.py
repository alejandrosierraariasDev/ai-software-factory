"""Verificador de C09 (entrega del Developer): sus afirmaciones contra `git diff`.

Ver control-plane/contract-verifiers.md. Cualquier omisión es un `false_claim`.
"""

from __future__ import annotations

import json
import re
import tomllib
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


_REQ_NAME = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def _req_name(spec: str) -> str | None:
    m = _REQ_NAME.match(spec)
    return m.group(1).lower().replace("_", "-") if m and not spec.lstrip().startswith("-") else None


def dependency_names(path: str, text: str | None) -> set[str]:
    """Paquetes que declara un fichero de dependencias (no el resto de su configuración)."""
    if not text:
        return set()
    name = path.rsplit("/", 1)[-1]
    specs: list[str] = []
    try:
        if name == "package.json":
            data = json.loads(text)
            for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                specs += list((data.get(key) or {}).keys())
        elif name == "pyproject.toml":
            data = tomllib.loads(text)
            project = data.get("project", {})
            specs += project.get("dependencies", [])
            for group in project.get("optional-dependencies", {}).values():
                specs += group
            for group in data.get("dependency-groups", {}).values():
                specs += [g for g in group if isinstance(g, str)]
            specs += data.get("build-system", {}).get("requires", [])
            poetry = data.get("tool", {}).get("poetry", {})
            specs += [k for k in poetry.get("dependencies", {}) if k != "python"]
            for group in poetry.get("group", {}).values():
                specs += list(group.get("dependencies", {}))
        else:
            specs = [x.split("#", 1)[0] for x in text.splitlines()]
    except (ValueError, AttributeError, TypeError):
        return set()
    return {n for s in specs if isinstance(s, str) and (n := _req_name(s))}


def names_file(declared: str, path: str) -> bool:
    """DECL-1 (0.175.0): ¿la prueba declarada es de este fichero? En FACT-80 el Arquitecto declaró
    `tests/e2e/explorador.spec.ts «sin sustituir nada…»` con su motivo; solo se aceptaba la ruta sola o
    `ruta::caso`, se le acusó tres veces de debilitar pruebas sin declararlo y la parte se bloqueó. Vale la
    ruta seguida de cualquier cosa que no sea parte de un nombre de fichero."""
    rest = declared.strip().removeprefix("./")
    if not rest.startswith(path):
        return False
    return not re.match(r"[\w./-]", rest[len(path) :])


def is_test_file(path: str) -> bool:
    return bool(_TEST_FILE.search(path))


def verify_submission(
    sub: ImplementationSubmission,
    repo: Path,
    *,
    allowed_paths: Sequence[str] = (),
    forbidden_paths: Sequence[str] = DEFAULT_FORBIDDEN,
    dependency_allowlist: Sequence[str] | None = None,
    earlier: Sequence[str] = (),
) -> VerificationResult:
    """`earlier` (CLAIM-3, 0.160.0): rutas ya declaradas en entregas rechazadas de este mismo tramo."""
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
    mine = git.authored_paths(repo, p.base_sha, p.commit_sha)  # CLAIM-2: sin lo que llega de dev
    real = {k: c for k, c in real.items() if k in mine}
    declared = {f.path: f.change for f in p.files_changed}

    # 1. files_changed == git diff. El tipo (add/modify) lo sabe git: equivocarlo no es mentir sobre lo
    # hecho, así que no se rechaza (0.51.0); sí declarar un borrado como otra cosa, o al revés.
    # CLAIM-3 (0.160.0): una entrega rechazada se queda en la rama y la repetición se compara con el mismo
    # punto de partida. En FACT-77 el Arquitecto borró un fichero que el intento anterior había creado (no
    # sale en el diff neto: «inexistente») y no repitió los que ya había declarado aquel («sin declarar»):
    # decía la verdad y se bloqueó. Lo declarado en el tramo cuenta, y lo tocado y deshecho no es inventado.
    undeclared = sorted(set(real) - set(declared) - set(earlier))
    phantom = sorted(set(declared) - set(real) - mine)
    wrong = sorted(
        k for k in set(real) & set(declared)
        if real[k] != declared[k] and "delete" in (real[k], declared[k])
    )  # fmt: skip
    if not (undeclared or phantom or wrong):
        verified.add("payload.files_changed")
    else:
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
    lines = {k: fl for k, fl in git.changed_lines(repo, p.base_sha, p.commit_sha).items() if k in mine}
    named = [t.test for t in p.tests_skipped_or_modified]
    touched = {path for path in lines if any(names_file(d, path) for d in named)}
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

    # 4. dependencias: nombres que aparecen en los ficheros de dependencias y no estaban
    new_deps = sorted(
        {
            name
            for path in lines
            if matches_any(path.rsplit("/", 1)[-1], DEPENDENCY_FILES)
            for name in dependency_names(path, git.show(repo, p.commit_sha, path))
            - dependency_names(path, git.show(repo, p.base_sha, path))
        }
    )
    declared_deps = [d.lower() for d in p.dependencies_added]
    looks_like_dep = [d for d in new_deps if not any(d in x for x in declared_deps)]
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
