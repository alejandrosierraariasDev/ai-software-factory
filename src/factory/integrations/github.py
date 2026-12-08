"""GitHub: el orquestador publica ramas, abre PR y mergea (nunca un agente). Usa la CLI `gh`.

Cada PR lleva una tabla con el historial del item: fecha, rol, actor, acción y regla aplicada.
Las reglas de gitflow se comprueban ANTES de cada operación.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from factory.control_plane import gitflow
from factory.control_plane.identity import audit_table

Exec = Callable[[list[str]], str]


class GitHubError(RuntimeError):
    pass


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise GitHubError(f"{' '.join(cmd[:3])}…: {proc.stderr.strip()[-1000:]}")
    return proc.stdout.strip()


def pr_body(item: str, summary: str, events: Iterable[Mapping[str, Any]]) -> str:
    return (
        f"## {item}\n\n{summary}\n\n"
        "### Historial (quién hizo qué)\n\n"
        f"{audit_table(events)}\n\n"
        "_Generado por el orquestador de la fábrica. Solo el orquestador mergea, y solo si el QE "
        "y las reglas coinciden con la CI en verde._\n"
    )


@dataclass
class GitHubGateway:
    repo: str  # owner/nombre
    exec: Exec = field(default=_run)

    def push_branch(self, workdir: str, branch: str, *, item: str) -> None:
        d = gitflow.push_policy(branch, "agent", own_item=item)
        if d.outcome != "allow":
            raise GitHubError("; ".join(d.reasons))
        self.exec(["git", "-C", workdir, "push", "--set-upstream", "origin", branch])

    def open_pr(self, head: str, base: str, title: str, body: str) -> str:
        if (
            gitflow.merge_policy(head, base, "orchestrator", gitflow.MergeContext(True, True)).rule_id
            == "GIT-1"
        ):
            raise GitHubError(f"Ruta de merge no permitida: {head} → {base}")
        return self.exec(
            [
                "gh",
                "pr",
                "create",
                "--repo",
                self.repo,
                "--head",
                head,
                "--base",
                base,
                "--title",
                title,
                "--body",
                body,
            ]
        )

    def ci_green(self, pr: str) -> bool:
        raw = self.exec(["gh", "pr", "checks", pr, "--repo", self.repo, "--json", "bucket"])
        buckets = [c["bucket"] for c in json.loads(raw or "[]")]
        return bool(buckets) and all(b in ("pass", "skipping") for b in buckets)

    def comment(self, pr: str, role: str, text: str) -> None:
        self.exec(["gh", "pr", "comment", pr, "--repo", self.repo, "--body", f"**[{role}]** {text}"])

    def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
        ctx = gitflow.MergeContext(ci_green=self.ci_green(pr), gate_allows=gate_allows)
        d = gitflow.merge_policy(head, base, "orchestrator", ctx)
        if d.outcome != "allow":
            raise GitHubError(f"{d.rule_id}: {'; '.join(d.reasons)}")
        self.exec(["gh", "pr", "merge", pr, "--repo", self.repo, "--merge", "--match-head-commit", head_sha])
