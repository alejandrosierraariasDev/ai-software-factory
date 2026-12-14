"""0.59.0 (DOCS-1): al pasar la historia completa a pro, el Developer documenta el producto."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from factory.agents.outputs import DeveloperOutput, FileChange
from factory.agents.runner import AgentCall, FakeRunner
from factory.control_plane.registry import Registry
from factory.control_plane.release import DOCS_SECTIONS, Releaser, docs_problems

README = "# App\n\n" + "".join(f"## {s}\n\nTexto. `npm start`\n\n" for s in DOCS_SECTIONS)
GREEN = [{"name": "gates de entrada en pre (dev)", "bucket": "pass", "link": ""}]


def _write_docs(root: Path, readme: str = README) -> None:
    (root / "README.md").write_text(readme)
    (root / "docs").mkdir(exist_ok=True)
    for f in ("arquitectura.md", "operacion.md"):
        (root / "docs" / f).write_text("# x\n")


def test_docs_need_every_section_and_real_commands(tmp_path: Path) -> None:
    assert docs_problems(tmp_path) == ["falta README.md"]
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"start": "node x"}}))
    _write_docs(tmp_path, README.replace("## Pruebas", "## Tests") + "Usa `npm run lanzar`.\n")
    problems = docs_problems(tmp_path)
    assert "README.md: falta la sección «## Pruebas»" in problems
    assert "README.md: «npm run lanzar» no existe en package.json" in problems
    _write_docs(tmp_path)
    assert docs_problems(tmp_path) == []


def _git(cwd: Path, *a: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True
    ).stdout.strip()


class Gh:
    def __init__(self, clone: Path) -> None:
        self.clone, self.merged, self.opened = clone, [], []  # type: ignore[var-annotated]

    def push_branch(self, workdir: str, branch: str, *, item: str) -> None:
        _git(Path(workdir), "push", "-q", "-f", "origin", branch)

    def find_pr(self, head: str, base: str) -> str | None:
        return None

    def open_pr(self, head: str, base: str, title: str, body: str) -> str:
        self.opened.append((head, base))
        return "PR-D" if base == "dev" else "PR-9"

    def pr_head(self, pr: str) -> str:
        return _git(self.clone, "rev-parse", "HEAD") if pr == "PR-D" else "sha"

    def checks(self, pr: str) -> list[dict[str, str]]:
        return GREEN

    def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
        self.merged.append((pr, head, base))

    def __getattr__(self, name: str) -> Any:  # el resto del paso a producción no se prueba aquí
        raise AssertionError(name)


def test_release_documents_the_product_before_going_to_production(tmp_path: Path) -> None:
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "dev", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    _git(clone, "config", "user.email", "t@t")
    _git(clone, "config", "user.name", "t")
    (clone / "package.json").write_text(json.dumps({"scripts": {"start": "node x"}}))
    (clone / "README.md").write_text("# viejo\n")  # 0.66.0: el README ya existía (FACT-1: «EADME.md»)
    _git(clone, "add", "-A")
    _git(clone, "commit", "-qm", "base")
    _git(clone, "push", "-q", "origin", "HEAD:dev")
    pkg = (clone / "package.json").read_text()

    def writes(call: AgentCall) -> DeveloperOutput:
        assert call.cwd == clone and call.write_allowed_paths == ("README.md", "docs/*")
        _write_docs(clone)
        (clone / "package.json").write_text("{}")  # fuera de la documentación: se deshace
        (clone / "borrador.txt").write_text("x")
        return DeveloperOutput(files_changed=[FileChange(path="README.md", change="modify")])

    reg, gh = Registry(), Gh(clone)
    runner = FakeRunner({"developer_docs": [writes]})
    r = Releaser(reg, gh, runner, "ine", lambda *a: _git(clone, *a), repo=clone, sleep=lambda _: None)  # type: ignore[arg-type]
    assert r.document("INE-1") is None
    assert gh.merged == [("PR-D", "feature/INE-1-docs", "dev")]
    shown = _git(clone, "show", "--name-only", "--format=", "feature/INE-1-docs")
    assert "README.md" in shown and "package.json" not in shown and "borrador.txt" not in shown
    assert _git(clone, "show", "feature/INE-1-docs:package.json") == pkg
    assert any(e["kind"] == "docs_merged" for e in reg.events("INE-1"))
    assert r.document("INE-1") is None and len(gh.merged) == 1  # una sola vez por historia


def test_incomplete_docs_stop_the_release(tmp_path: Path) -> None:
    def lazy(call: AgentCall) -> DeveloperOutput:
        assert call.cwd is not None
        (call.cwd / "README.md").write_text("# App\n")
        return DeveloperOutput(files_changed=[FileChange(path="README.md", change="add")])

    clone = tmp_path / "c"
    clone.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "dev", str(clone)], check=True)
    r = Releaser(Registry(), Gh(clone), FakeRunner({"developer_docs": [lazy, lazy]}), "ine",  # type: ignore[arg-type]
                 lambda *a: "" if a[0] == "fetch" else _git(clone, *a) if a[0] != "checkout" else "",
                 repo=clone, sleep=lambda _: None)  # fmt: skip
    why = r.document("INE-1")
    assert why is not None and "Qué hace" in why
