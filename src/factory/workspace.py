"""Espacio de trabajo de un item: repositorio del producto + directorio oculto de tests del QE.

El directorio oculto vive FUERA del repositorio del Developer (no lo tiene montado ni puede leerlo).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from factory.agents.outputs import HiddenTestFile
from factory.contracts.models import QualityStrategy, TestResult
from factory.control_plane import identity
from factory.quality.harness import run_hidden_tests

UNION_FILES = frozenset({"qa/lecciones-developer.md"})  # MERGE-UNION-1: se suman los dos lados


class HiddenHarness(Protocol):
    def run(self, repo: Path, hidden_dir: Path, strategy: QualityStrategy) -> list[TestResult]: ...


@dataclass
class LocalPythonHarness:
    """Para la demo y los tests de la fábrica: pytest en esta máquina contra un repo Python."""

    python: str = sys.executable

    def run(self, repo: Path, hidden_dir: Path, strategy: QualityStrategy) -> list[TestResult]:
        return run_hidden_tests(repo, hidden_dir, strategy, python=self.python)


class WorkspaceError(RuntimeError):
    pass


class GitWorkspace:
    def __init__(
        self,
        repo: Path,
        hidden_dir: Path,
        sources: dict[str, str],
        *,
        python: str = sys.executable,
        harness: HiddenHarness | None = None,
    ) -> None:
        self.repo = repo.resolve()
        self.hidden_dir = hidden_dir.resolve()
        self._sources = sources
        self.python = python
        self.harness: HiddenHarness = harness or LocalPythonHarness(python)
        if self.hidden_dir.is_relative_to(self.repo):
            raise WorkspaceError(
                "Los tests ocultos del QE no pueden estar dentro del repositorio del Developer"
            )
        self._flatten_hidden()

    def _flatten_hidden(self) -> None:
        """PATH-2 (0.167.0): las pruebas que ya se guardaron en `<suite>/<suite>/` antes de PATH-1 (FACT-79)
        se suben a su sitio, para que la tarea no gaste otra ronda en descubrir que no se ejecutan."""
        for suite in ("blackbox", "native"):
            nested = self.hidden_dir / suite / suite
            while nested.is_dir():
                for child in list(nested.iterdir()):
                    target = nested.parent / child.name
                    if target == nested:  # un `<suite>/<suite>/<suite>`: se aparta para no pisarse
                        target = nested.parent / f".{suite}-anidada"
                    if target.is_dir():
                        shutil.rmtree(target)
                    elif target.exists():
                        target.unlink()
                    child.rename(target)
                nested.rmdir()
                again = nested.parent / f".{suite}-anidada"
                if again.is_dir():
                    again.rename(nested)

    # ------------------------------------------------------------------ fuentes
    def sources(self) -> dict[str, str]:
        return dict(self._sources)

    # ------------------------------------------------------------------ git
    def _git(self, *args: str, env: dict[str, str] | None = None) -> str:
        import os

        proc = subprocess.run(
            ["git", "-C", str(self.repo), *args],
            capture_output=True,
            text=True,
            errors="replace",
            env={**os.environ, **(env or {})},
            check=False,
        )
        if proc.returncode != 0:
            raise WorkspaceError(proc.stderr.strip())
        return proc.stdout.strip()

    def head(self) -> str:
        return self._git("rev-parse", "HEAD")

    def discard_changes(self) -> None:
        """Descarta lo no confirmado (respeta lo ignorado, como `.env`)."""
        self._git("reset", "--hard")
        self._git("clean", "-fd")

    def reset_to(self, sha: str) -> None:
        """Vuelve la rama a un commit anterior suyo (la mejor entrega), sin tocar lo ignorado."""
        self._git("reset", "--hard", sha)
        self._git("clean", "-fd")

    def discard_outside(self, prefix: str) -> list[str]:
        """Deshace lo que un agente dejó fuera de `prefix` (borradores, cachés). Devuelve qué quitó."""
        tracked = [p for p in self._git("diff", "--name-only", "HEAD").splitlines() if p]
        loose = [p for p in self._git("ls-files", "--others", "--exclude-standard").splitlines() if p]
        out_t = [p for p in tracked if not p.startswith(prefix)]
        out_l = [p for p in loose if not p.startswith(prefix)]
        if out_t:
            self._git("checkout", "HEAD", "--", *out_t)
        for p in out_l:
            target = self.repo / p.rstrip("/")
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)  # p. ej. un repositorio git de prueba anidado
            else:
                target.unlink(missing_ok=True)
            parent = target.parent
            while parent != self.repo and parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent
        return sorted(out_t + out_l)

    def has_commit(self, sha: str) -> bool:
        try:
            self._git("cat-file", "-e", f"{sha}^{{commit}}")
            return True
        except WorkspaceError:
            return False

    def _has_remote(self) -> bool:
        return bool(self._git("remote"))

    def save_feature(self, item: str) -> None:
        """Deja en GitHub lo ya confirmado en la rama del item (para seguir en otra máquina)."""
        if self._has_remote():
            self._git("push", "--force", "origin", f"feature/{item}")

    def restore_feature(self, item: str) -> bool:
        """Vuelve a la rama del item tal como se guardó. Lo no confirmado se descarta: ese paso se repite."""
        branch = f"feature/{item}"
        if self._has_remote():
            try:
                self._git("fetch", "origin", f"+{branch}:refs/remotes/origin/{branch}")
                self._git("checkout", "-B", branch, f"origin/{branch}")
                self._git("reset", "--hard")
                self._git("clean", "-fd")
                return True
            except WorkspaceError:
                pass
        try:
            self._git("checkout", branch)
            self._git("reset", "--hard")
            self._git("clean", "-fd")
            return True
        except WorkspaceError:
            return False

    def start_feature(self, item: str, base: str = "dev") -> str:
        branch = f"feature/{item}"
        self._git("checkout", "-B", branch, base)
        return self.head()

    def discard_untracked(self, paths: tuple[str, ...]) -> None:
        """Borra lo no versionado (también lo ignorado) bajo esas rutas: restos de mediciones locales."""
        present = [p for p in paths if p.startswith(":(") or (self.repo / p).exists()]
        if present:
            self._git("clean", "-fdxq", "--", *present)

    def commit_all(
        self,
        *,
        role: str,
        item: str,
        message: str,
        session_id: str,
        model: str | None,
        contract_ref: str | None = None,
    ) -> str:
        """Commit de todo lo que haya cambiado, firmado con la identidad del rol."""
        self._git("add", "-A")
        if not self._git("status", "--porcelain"):
            return self.head()
        trailers = identity.commit_trailers(
            role=role, item=item, session_id=session_id, model=model, contract_ref=contract_ref
        )
        self._git(
            "commit", "-m", f"{message}\n\n{trailers}", env=identity.git_env(identity.identity_for(role))
        )
        return self.head()

    def changed_files(self, base: str, head: str) -> list[str]:
        out = self._git("diff", "--name-only", base, head)
        return [line for line in out.splitlines() if line]

    def diff(self, base: str, head: str) -> str:
        return self._git("diff", base, head)

    def integrate(self, base: str, *, item: str) -> list[str]:
        """SYNC-1 (0.63.0): trae `base` (dev) a la rama del item antes de entregar. Devuelve los ficheros en
        conflicto, con la fusión a medias para resolverla; [] si ya estaba al día o se fusionó sola."""
        if self._has_remote():
            self._git("fetch", "--prune", "origin")
        try:
            self._git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
        except WorkspaceError:
            return []  # sin esa rama (p. ej. el primer item) no hay nada que traer
        try:
            self._git("merge-base", "--is-ancestor", base, "HEAD")
            return []
        except WorkspaceError:
            pass
        orch = identity.IDENTITIES["orchestrator"]
        msg = f"Merge {base} → feature/{item}\n\nFactory-Role: orchestrator\nFactory-Item: {item}"
        try:
            self._git("merge", "--no-ff", base, "-m", msg, env=identity.git_env(orch))
            return []
        except WorkspaceError:
            files = [f for f in self._git("diff", "--name-only", "--diff-filter=U").splitlines() if f]
            if not files:
                self._git("merge", "--abort")
                raise
            left = [f for f in files if not self._resolve_factory_file(f)]
            if not left:  # MERGE-UNION-1: solo chocaban ficheros de la fábrica, ya resueltos
                self._git("commit", "--no-edit", env=identity.git_env(orch))
            return left

    def _resolve_factory_file(self, path: str) -> bool:
        """MERGE-UNION-1 (0.152.0): FACT-69 se bloqueó porque dos partes añadieron a la vez su lección al
        final de qa/lecciones-developer.md; es de la fábrica y el Arquitecto no puede tocarlo. Las lecciones
        se suman (se conservan las de los dos lados) y la evidencia de cada parte es la de esta rama."""
        if path in UNION_FILES:
            stages = []
            for n in (2, 1, 3):  # nuestra, común, la de dev
                try:
                    stages.append(self._git("show", f":{n}:{path}") + "\n")  # _git recorta el último salto
                except WorkspaceError:
                    stages.append("")
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                names = []
                for name, text in zip(("ours", "base", "theirs"), stages, strict=True):
                    (Path(tmp) / name).write_text(text, encoding="utf-8")
                    names.append(str(Path(tmp) / name))
                merged = subprocess.run(["git", "merge-file", "-p", "--union", *names], capture_output=True,
                                        text=True, check=False).stdout  # fmt: skip
            (self.repo / path).write_text(merged, encoding="utf-8")
        elif path.startswith("qa/evidence/"):
            self._git("checkout", "--ours", "--", path)
        else:
            return False
        self._git("add", "--", path)
        return True

    def unresolved(self, files: list[str]) -> list[str]:
        """Ficheros que aún tienen marcadores de conflicto."""
        out = []
        for f in files:
            path = self.repo / f
            text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
            if any(line.startswith(("<<<<<<< ", ">>>>>>> ")) for line in text.splitlines()):
                out.append(f)
        return out

    def merge(self, source: str, target: str, *, item: str) -> str:
        """Merge sin fast-forward, firmado por el orquestador (la política de gitflow se comprueba antes)."""
        orch = identity.IDENTITIES["orchestrator"]
        self._git("checkout", target)
        self._git(
            "merge",
            "--no-ff",
            source,
            "-m",
            f"Merge {source} → {target}\n\nFactory-Role: orchestrator\nFactory-Item: {item}",
            env=identity.git_env(orch),
        )
        return self.head()

    # ------------------------------------------------------------------ tests ocultos (QE)
    def write_hidden_tests(self, files: list[HiddenTestFile]) -> None:
        """Sustituye por completo los tests ocultos (no quedan restos de versiones anteriores)."""

        if self.hidden_dir.exists():
            shutil.rmtree(self.hidden_dir)
        self.hidden_dir.mkdir(parents=True)
        for f in files:
            suite_dir = (self.hidden_dir / f.suite).resolve()
            target = (suite_dir / f.path).resolve()
            if not target.is_relative_to(suite_dir):
                raise WorkspaceError(f"Ruta de test fuera del directorio oculto: {f.path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f.content, encoding="utf-8")

    def hidden_test_files(self) -> list[HiddenTestFile]:
        """PATCH-1 (0.174.0): las pruebas ocultas tal como están guardadas, para corregir sobre ellas."""
        found: list[HiddenTestFile] = []
        for suite in ("blackbox", "native"):
            root = self.hidden_dir / suite
            for f in sorted(root.rglob("*")) if root.is_dir() else []:
                if not f.is_file():
                    continue
                try:
                    text = f.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                found.append(HiddenTestFile(path=str(f.relative_to(root)), content=text, suite=suite))
        return found

    def hidden_sources(self, limit: int = 60000) -> str:
        """0.49.0 (VER-1): el código de los tests ocultos y sus dobles, para que el verificador del QE pueda
        ver si el fallo está en el propio test. Nunca llega al Developer."""
        if not self.hidden_dir.is_dir():
            return ""
        parts: list[str] = []
        for f in sorted(self.hidden_dir.rglob("*")):
            if not f.is_file() or f.suffix not in {".py", ".ts", ".js", ".mjs", ".json", ".sh"}:
                continue
            try:
                parts.append(f"## {f.relative_to(self.hidden_dir)}\n{f.read_text(encoding='utf-8')}")
            except UnicodeDecodeError:
                continue
        return "\n\n".join(parts)[:limit]

    def run_hidden(self, strategy: QualityStrategy) -> list[TestResult]:
        return self.harness.run(self.repo, self.hidden_dir, strategy)
