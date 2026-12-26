"""Cómo sale el trabajo de un item: en local (demo y tests) o por GitHub (productos reales).

- `prepare`: crea la rama `feature/<item>` desde `dev` actualizado.
- `deliver`: lleva la rama a `dev`. En GitHub: push, PR con el historial, espera a la CI del producto
  (sus gates) y merge con `--match-head-commit`; la protección de rama impide cualquier atajo.

Si la CI falla, devuelve QUÉ gates fallaron (leídas del informe del evaluador) para que el
orquestador lo trate como un hallazgo más; nunca se mergea en rojo.
"""

from __future__ import annotations

import json
import tempfile
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from factory.integrations.github import GitHubError, GitHubGateway, pr_body
from factory.workspace import GitWorkspace

Status = Literal["merged", "ci_failed", "blocked", "behind"]  # behind: PAR-3 (0.98.0)


@dataclass(frozen=True)
class DeliveryOutcome:
    status: Status
    detail: str = ""
    failures: tuple[str, ...] = ()  # gates o checks que fallaron
    pr: str | None = None
    sha: str | None = None
    product_problem: bool = False  # el fallo no es del código del Developer (p. ej. el plan o el gitflow)
    metrics: Mapping[str, float] = field(default_factory=dict)  # medidas de la CI en verde (trinquetes)


class Publisher(Protocol):
    def prepare(self, item: str) -> str: ...

    def deliver(
        self, item: str, *, head_sha: str, events: Iterable[Mapping[str, Any]]
    ) -> DeliveryOutcome: ...


@dataclass
class LocalPublisher:
    workspace: GitWorkspace

    def prepare(self, item: str) -> str:
        return self.workspace.start_feature(item)

    def deliver(self, item: str, *, head_sha: str, events: Iterable[Mapping[str, Any]]) -> DeliveryOutcome:
        sha = self.workspace.merge(f"feature/{item}", "dev", item=item)
        return DeliveryOutcome("merged", sha=sha)


# Checks del pipeline del producto que NO dependen del código del Developer.
PRODUCT_CHECKS = ("gitflow", "stack declarado", "plan de gates íntegro")
# CI-RETRY-1 (0.74.0): métricas que solo mide una herramienta (no las da ningún fichero del producto). Si la
# herramienta no pudo medir (p. ej. opengrep sin poder bajar sus reglas: «código 7»), la gate sale «sin
# evidencia» y no es culpa del código: FACT-20 volvió al Arquitecto por eso. Se relanza la CI una vez.
TOOL_METRICS = ("vulnerabilities_high_critical", "secrets_found", "sbom_generated", "license_violations")


# Lo que responde GitHub al fusionar una rama que dev ha dejado atrás (PAR-3).
# MERGE-CONFLICT-1 (0.134.0): en FACT-60 otra parte entró en dev mientras esperaba su CI y dejó conflictos;
# «has merge conflicts» acababa en «error interno» y bloqueaba la parte. Es lo mismo que ir por detrás:
# se trae dev (el Arquitecto resuelve los conflictos, SYNC-1) y se entrega otra vez.
# MERGE-CONFLICT-2 (0.149.0): FACT-69, «is not mergeable: the merge commit cannot be cleanly created». Cada
# mensaje nuevo bloqueaba otra vez: además de la lista, tras un merge rechazado se pregunta a GitHub si la
# rama va por detrás o choca con dev.
BEHIND_MESSAGES = ("required status checks are expected", "is not up to date", "Head branch was modified",
                   "has merge conflicts", "is not mergeable", "cannot be cleanly created")  # fmt: skip


def tool_flake(gates: Iterable[str]) -> bool:
    """Todas las gates en rojo son métricas de herramienta sin medir (líneas «CI: …» del registro aparte)."""
    red = [g for g in gates if not g.startswith("CI: ")]
    return bool(red) and all(g.split(":")[0].strip() in TOOL_METRICS and "sin evidencia" in g for g in red)


@dataclass
class GitHubPublisher:
    workspace: GitWorkspace
    github: GitHubGateway
    timeout_s: int = 3600
    # WAIT-2 (0.161.0): tope mientras la CI sigue en marcha. La de FACT-75 tardó 65 min y salió en verde;
    # la fábrica se rindió a los 60, cuatro minutos antes. La hora es para una CI que ni arranca.
    running_timeout_s: int = 3 * 3600
    poll_s: int = 30
    sleep: Callable[[float], None] = field(default=time.sleep)

    def _git(self, *args: str) -> str:
        return self.workspace._git(*args)  # noqa: SLF001 - misma pieza, distinto canal

    def prepare(self, item: str) -> str:
        self._git("fetch", "--prune", "origin")
        self._git("checkout", "-B", "dev", "origin/dev")
        return self.workspace.start_feature(item, base="origin/dev")

    def _wait(self, pr: str, head_sha: str | None = None) -> list[dict[str, str]] | None:
        """Checks de la PR cuando acaban (GIT-4, 0.42.6): del commit subido y con la misma lista en dos
        lecturas seguidas. Al empezar una CI, GitHub enseña solo los trabajos rápidos ya en verde; los que
        dependen de ellos aún no existen."""
        waited, last = 0, None
        while True:
            fresh = head_sha is None or self.github.pr_head(pr) == head_sha
            checks = self.github.checks(pr) if fresh else []
            conflicted = getattr(self.github, "conflicted", None)
            if fresh and not checks and conflicted and conflicted(pr):
                return None  # WAIT-1: con conflictos no hay CI; esperarla era perder una hora (FACT-69)
            done = bool(checks) and all(c["bucket"] not in ("pending", "") for c in checks)
            names = sorted(c["name"] for c in checks) if done else None
            if done and names == last:
                return checks
            last = names
            started = bool(checks)  # en marcha, o recién acabada y a falta de la segunda lectura
            limit = max(self.timeout_s, getattr(self, "running_timeout_s", 0)) if started else self.timeout_s
            if waited >= limit:
                return [{"name": "timeout", "bucket": "fail", "link": ""}]
            self.sleep(self.poll_s)
            waited += self.poll_s

    def _restarted(self, pr: str, polls: int = 20) -> None:
        """Tras relanzar, espera a ver algún trabajo en marcha: si no, `_wait` tomaría el rojo de antes."""
        for _ in range(polls):
            if any(c["bucket"] == "pending" for c in self.github.checks(pr)):
                return
            self.sleep(self.poll_s)

    def _behind_after_refusal(self, pr: str, tries: int = 3) -> bool:
        """MERGE-CONFLICT-2: GitHub tarda unos segundos en recalcular el estado tras moverse dev."""
        for _ in range(tries):
            if self.github.behind(pr):
                return True
            self.sleep(self.poll_s)
        return False

    def deliver(self, item: str, *, head_sha: str, events: Iterable[Mapping[str, Any]]) -> DeliveryOutcome:
        head = f"feature/{item}"
        self.github.push_branch(str(self.workspace.repo), head, item=item)
        body = pr_body(item, "Entrega del item por la fábrica.", events)
        pr = self.github.find_pr(head, "dev") or self.github.open_pr(head, "dev", f"{item}: entrega", body)
        checks = self._wait(pr, head_sha)
        if checks is None:
            return DeliveryOutcome("behind", detail="la rama choca con dev y GitHub no lanza su CI", pr=pr)
        failed = [c for c in checks if c["bucket"] not in ("pass", "skipping")]
        gates = self.github.failed_gates(failed) if failed else []
        if failed and tool_flake(gates):  # CI-RETRY-1: una herramienta no pudo medir; se relanza una vez
            self.github.rerun_failed(pr, failed)
            self._restarted(pr)
            checks = self._wait(pr, head_sha) or []
            failed = [c for c in checks if c["bucket"] not in ("pass", "skipping")]
            gates = self.github.failed_gates(failed) if failed else []
        if failed:
            names = tuple(c["name"] for c in failed)
            product_problem = any(n in PRODUCT_CHECKS or n == "timeout" for n in names)
            return DeliveryOutcome(
                "ci_failed",
                detail="CI en rojo: " + ", ".join(names),
                failures=tuple(gates) or names,
                pr=pr,
                product_problem=product_problem,
            )
        metrics = self.github.gate_metrics(checks)
        # PAR-3 (0.98.0): con dos partes a la vez, la otra puede entrar en dev mientras esta espera su CI.
        # La rama queda atrás y GitHub no la fusiona («5 of 5 required status checks are expected»). Se
        # avisa para que la fábrica traiga dev y vuelva a entregar, en vez de bloquear (FACT-35).
        if self.github.behind(pr):
            return DeliveryOutcome("behind", detail="dev avanzó mientras se esperaba la CI", pr=pr)
        try:
            self.github.merge(pr, head, "dev", head_sha=head_sha, gate_allows=True)
        except GitHubError as e:
            if not any(m in str(e) for m in BEHIND_MESSAGES) and not self._behind_after_refusal(pr):
                raise
            return DeliveryOutcome("behind", detail=str(e)[:200], pr=pr)
        self._git("fetch", "--prune", "origin")
        self._git("checkout", "-B", "dev", "origin/dev")
        return DeliveryOutcome("merged", pr=pr, sha=self._git("rev-parse", "HEAD"), metrics=metrics)


def read_gate_report(directory: Path) -> list[str]:
    """Gates suspensas del informe del evaluador (`reports/gates-*.json`) dentro de la evidencia de la CI."""
    out: list[str] = []
    for f in sorted(directory.rglob("gates-*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        out += [f"{r['name']}: {r['reason']} (valor {r['value']}, umbral {r['threshold']})"
                for r in data.get("results", []) if not r.get("passed")]  # fmt: skip
        out += [f"trinquete {r['metric']}: {r['value']} frente a {r['baseline']}"
                for r in data.get("ratchets", []) if not r.get("passed")]  # fmt: skip
    return out


def read_gate_values(directory: Path) -> dict[str, float]:
    """Valores medidos por la CI (informe del evaluador), para actualizar la referencia de los trinquetes."""
    out: dict[str, float] = {}
    for f in sorted(directory.rglob("gates-*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        for r in [*data.get("results", []), *data.get("ratchets", [])]:
            name, value = r.get("name") or r.get("metric"), r.get("value")
            if name and isinstance(value, int | float):
                out[str(name)] = float(value)
    return out


def download_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="factory-evidence-"))
