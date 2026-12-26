"""GitHub: el orquestador publica ramas, abre PR y mergea (nunca un agente). Usa la CLI `gh`.

Cada PR lleva una tabla con el historial del item: fecha, rol, actor, acción y regla aplicada.
Las reglas de gitflow se comprueban ANTES de cada operación.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from factory.control_plane import gitflow
from factory.control_plane.identity import audit_table

Exec = Callable[[list[str]], str]


class GitHubError(RuntimeError):
    pass


def _run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", check=False)
    if proc.returncode != 0:
        raise GitHubError(f"{' '.join(cmd[:3])}…: {proc.stderr.strip()[-1000:]}")
    return proc.stdout.strip()


def _bucket(check: Mapping[str, Any]) -> dict[str, str]:
    """Normaliza un check de Actions (status/conclusion) o un estado clásico (state)."""
    name = str(check.get("name") or check.get("context") or "?")
    link = str(check.get("detailsUrl") or check.get("targetUrl") or "")
    if "state" in check and "status" not in check:
        state = str(check["state"]).upper()
        bucket = {"SUCCESS": "pass", "PENDING": "pending", "EXPECTED": "pending"}.get(state, "fail")
    elif str(check.get("status", "")).upper() != "COMPLETED":
        bucket = "pending"
    else:
        conclusion = str(check.get("conclusion", "")).upper()
        bucket = {"SUCCESS": "pass", "NEUTRAL": "pass", "SKIPPED": "skipping"}.get(conclusion, "fail")
    out = {"name": name, "bucket": bucket, "link": link}
    return out | ({"workflow": str(check["workflowName"])} if check.get("workflowName") else {})


PAGES_WORKFLOW, PAGES_JOB = "pages", "publicar"  # la publicación en Pages (fichero de la fábrica)


def is_publication(check: Mapping[str, str]) -> bool:
    """El flujo que publica dev en Pages no es una gate: lo activa y relanza la Entrega (RELEASE-9)."""
    return check.get("workflow") == PAGES_WORKFLOW or check.get("name") == PAGES_JOB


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
    # INCR-2 (0.164.0): dónde dejar lo que la CI ya probó de la mutación, para la prueba previa local
    mutation_cache: Path | None = None

    def push_branch(self, workdir: str, branch: str, *, item: str) -> None:
        d = gitflow.push_policy(branch, "agent", own_item=item)
        if d.outcome != "allow":
            raise GitHubError("; ".join(d.reasons))
        # La rama feature/<item> es solo de este item: si la historia empezó de nuevo, la remota es la
        # versión vieja y se sustituye (dev y main nunca llegan aquí: push_policy no lo permite).
        force = ["--force"] if branch.startswith("feature/") else []
        self.exec(["git", "-C", workdir, "push", *force, "--set-upstream", "origin", branch])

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

    def find_pr(self, head: str, base: str) -> str | None:
        raw = self.exec(
            ["gh", "pr", "list", "--repo", self.repo, "--head", head, "--base", base, "--state", "open",
             "--json", "url"]
        )  # fmt: skip
        prs = json.loads(raw or "[]")
        return str(prs[0]["url"]) if prs else None

    def pr_head(self, pr: str) -> str:
        """Commit al que apunta ahora la PR."""
        return self.exec(
            ["gh", "pr", "view", pr, "--repo", self.repo, "--json", "headRefOid", "-q", ".headRefOid"]
        )

    def checks(self, pr: str) -> list[dict[str, str]]:
        """Checks del último commit de la PR: nombre, estado (pass/fail/pending/skipping) y enlace.

        Se usa `gh pr view` (siempre termina bien), no `gh pr checks` (sale con error si hay pendientes)."""
        raw = self.exec(["gh", "pr", "view", pr, "--repo", self.repo, "--json", "statusCheckRollup"])
        rollup = (json.loads(raw or "{}") or {}).get("statusCheckRollup") or []
        return [_bucket(c) for c in rollup]

    def has_file(self, path: str, *, ref: str) -> bool:
        """COPY-1 (0.99.0): si el fichero está en la rama, sin tocar ninguna copia local."""
        try:
            self.exec(["gh", "api", f"repos/{self.repo}/contents/{path}?ref={ref}", "--jq", ".path"])
        except GitHubError:
            return False
        return True

    def behind(self, pr: str) -> bool:
        """PAR-3 (0.98.0): dev tiene commits que la rama de la PR no tiene."""
        state = self.exec(
            [
                "gh",
                "pr",
                "view",
                pr,
                "--repo",
                self.repo,
                "--json",
                "mergeStateStatus",
                "-q",
                ".mergeStateStatus",
            ]
        )
        return state.strip() in ("BEHIND", "DIRTY")  # MERGE-CONFLICT-1: DIRTY = conflictos con dev

    def conflicted(self, pr: str) -> bool:
        """WAIT-1 (0.144.0): la PR choca con dev. GitHub no lanza la CI de una PR con conflictos."""
        state = self.exec(["gh", "pr", "view", pr, "--repo", self.repo, "--json", "mergeStateStatus",
                           "-q", ".mergeStateStatus"])  # fmt: skip
        return state.strip() == "DIRTY"

    def ci_green(self, pr: str) -> bool:
        """RELEASE-12 (0.94.0): la publicación en Pages tampoco cuenta aquí, igual que al esperar la CI
        (RELEASE-9). FACT-25 tenía todas sus gates en verde y no pasaba a producción por un fallo pasajero de
        GitHub al publicar dev."""
        buckets = [c["bucket"] for c in self.checks(pr) if not is_publication(c)]
        return bool(buckets) and all(b in ("pass", "skipping") for b in buckets)

    def _download(self, checks: list[dict[str, str]]) -> list[Path]:
        from factory.control_plane.publisher import download_dir

        runs = {m.group(1) for c in checks if (m := re.search(r"/runs/(\d+)", c.get("link", "")))}
        dirs = []
        for run in sorted(runs):
            target = download_dir()
            try:
                self.exec(["gh", "run", "download", run, "--repo", self.repo, "--dir", str(target)])
            except GitHubError:
                continue
            dirs.append(target)
            self._keep_mutation(target)
        return dirs

    def _keep_mutation(self, evidence: Path) -> bool:
        """INCR-2 (0.164.0): la CI ya hace la mutación entera en cada entrega y deja su informe incremental
        en la evidencia. Se guarda para que la prueba previa local solo pruebe lo que cambia."""
        from factory.control_plane.preflight import INCREMENTAL

        found = next(iter(sorted(evidence.rglob(INCREMENTAL))), None) if self.mutation_cache else None
        if found is None or self.mutation_cache is None:
            return False
        try:
            self.mutation_cache.mkdir(parents=True, exist_ok=True)
            tmp = self.mutation_cache / f".{INCREMENTAL}.ci"
            shutil.copyfile(found, tmp)
            os.replace(tmp, self.mutation_cache / INCREMENTAL)
        except OSError:
            return False
        return True

    def seed_mutation(self) -> bool:
        """Si aún no hay nada guardado (primera vez, o se perdió el estado), lo trae de la última CI en
        verde del producto. Nunca lanza: sin ello, la prueba previa sigue como antes."""
        from factory.control_plane.preflight import INCREMENTAL
        from factory.control_plane.publisher import download_dir

        if self.mutation_cache is None or (self.mutation_cache / INCREMENTAL).is_file():
            return False
        try:
            listing = ["gh", "run", "list", "--repo", self.repo, "--event", "pull_request"]
            listing += ["--status", "success", "--limit", "5", "--json", "databaseId"]
            runs = json.loads(self.exec(listing))
        except (GitHubError, ValueError):
            return False
        for run in runs:
            target = download_dir()
            try:
                self.exec(["gh", "run", "download", str(run["databaseId"]), "--repo", self.repo,
                           "--dir", str(target)])  # fmt: skip
            except GitHubError:
                continue
            if self._keep_mutation(target):
                return True
        return False

    def gate_metrics(self, checks: list[dict[str, str]]) -> dict[str, float]:
        """Medidas de la CI en verde (para la referencia de los trinquetes)."""
        from factory.control_plane.publisher import read_gate_values

        out: dict[str, float] = {}
        for d in self._download([c for c in checks if c["bucket"] == "pass"]):
            out |= read_gate_values(d)
        return out

    def failed_gates(self, failed_checks: list[dict[str, str]]) -> list[str]:
        """Descarga la evidencia de la CI y devuelve qué gates fallaron (lista vacía si no hay informe)."""
        from factory.control_plane.preflight import annotate, details
        from factory.control_plane.publisher import read_gate_report

        # E2E-1 (0.140.0): igual que la prueba previa (DETAIL-1, UNIT-1), cada gate que falla en la CI lleva
        # lo concreto que falla (prueba, mutante, línea), sacado de la evidencia que ya se descarga
        gates = [line for d in self._download(failed_checks)
                 for line in annotate(tuple(read_gate_report(d)), details(d, d))]  # fmt: skip
        return gates + self.log_errors(failed_checks)

    def log_errors(self, failed_checks: list[dict[str, str]], limit: int = 25) -> list[str]:
        """Líneas de error del registro de la CI (p. ej. «Missing script: build»): el porqué de una gate
        «sin evidencia», para que el Developer sepa qué arreglar."""
        runs = {m.group(1) for c in failed_checks if (m := re.search(r"/runs/(\d+)", c.get("link", "")))}
        out: list[str] = []
        for run in sorted(runs):
            try:
                log = self.exec(["gh", "run", "view", run, "--repo", self.repo, "--log-failed"])
            except GitHubError:
                continue
            for line in log.splitlines():
                text = line.split("\t")[-1]
                text = re.sub(r"^\S+Z ", "", text).strip()
                # 0.42.9: el evaluador sale con «Métrica X con valores distintos…» sin marca de error
                evaluator = text.startswith("Métrica ") and "valores distintos" in text
                marked = "##[error]" in text or "npm error" in text or evaluator
                if marked and "Process completed" not in text:
                    text = "CI: " + text.replace("##[error]", "").strip()
                    if text not in out:
                        out.append(text[:300])
        return out[:limit]

    def rerun_failed(self, pr: str, failed_checks: list[dict[str, str]]) -> None:
        """Relanza solo los trabajos en rojo de esas ejecuciones (CI-RETRY-1, 0.74.0).

        CI-RETRY-2 (0.81.0): el token de la fábrica puede no tener permiso para relanzar (FACT-24: «Resource
        not accessible by personal access token»). Entonces se cierra y se reabre la PR: GitHub vuelve a
        lanzar la CI con el permiso de las PR, que la fábrica sí tiene."""
        runs = {m.group(1) for c in failed_checks if (m := re.search(r"/runs/(\d+)", c.get("link", "")))}
        try:
            for run in sorted(runs):
                self.exec(["gh", "run", "rerun", run, "--failed", "--repo", self.repo])
        except GitHubError:
            self.exec(["gh", "pr", "close", pr, "--repo", self.repo])
            self.exec(["gh", "pr", "reopen", pr, "--repo", self.repo])

    def close_stale_fixes(self, item: str) -> list[str]:
        """Al pasar `item` a producción, sus arreglos aún abiertos ya no sirven (0.43.0): se cierran."""
        raw = self.exec(["gh", "pr", "list", "--repo", self.repo, "--state", "open", "--json",
                         "number,headRefName", "-q", '.[]|"\\(.number) \\(.headRefName)"'])  # fmt: skip
        closed = []
        for line in raw.splitlines():
            number, _, head = line.partition(" ")
            if head.startswith(f"feature/{item}-fix"):
                why = f"Cerrada por la fábrica: {item} ya está en producción; este arreglo quedó obsoleto."
                self.exec(["gh", "pr", "close", number, "--repo", self.repo, "--comment", why])
                closed.append(number)
        return closed

    def branch_sha(self, branch: str) -> str:
        return self.exec(["gh", "api", f"repos/{self.repo}/branches/{branch}", "--jq", ".commit.sha"])

    def tag(self, name: str, sha: str) -> None:
        """Etiqueta ligera en GitHub (las etiquetas no están protegidas; solo las crea el orquestador)."""
        self.exec(["gh", "api", "-X", "POST", f"repos/{self.repo}/git/refs",
                   "-f", f"ref=refs/tags/{name}", "-f", f"sha={sha}"])  # fmt: skip

    def comment(self, pr: str, role: str, text: str) -> None:
        self.exec(["gh", "pr", "comment", pr, "--repo", self.repo, "--body", f"**[{role}]** {text}"])

    def merge(self, pr: str, head: str, base: str, *, head_sha: str, gate_allows: bool) -> None:
        ctx = gitflow.MergeContext(ci_green=self.ci_green(pr), gate_allows=gate_allows)
        d = gitflow.merge_policy(head, base, "orchestrator", ctx)
        if d.outcome != "allow":
            raise GitHubError(f"{d.rule_id}: {'; '.join(d.reasons)}")
        self.exec(["gh", "pr", "merge", pr, "--repo", self.repo, "--merge", "--match-head-commit", head_sha])

    # ------------------------------------------------------------------ Release: GitHub Pages (0.26.0)
    def publish_pages(
        self,
        *,
        log: Callable[[str], None] = print,
        wait_s: int = 900,
        poll_s: int = 20,
        sleep: Callable[[float], None] | None = None,
    ) -> str:
        """Publica la web de `dev` en GitHub Pages y devuelve su URL. Activa Pages (por flujo de Actions)
        si no lo está, deja que `dev` despliegue y espera al flujo `pages.yml` del último commit de dev;
        si no hay ninguno bueno (p. ej. corrió antes de activar Pages), lo lanza de nuevo."""
        import time

        wait = sleep or time.sleep
        api = f"repos/{self.repo}"
        try:
            info = json.loads(self.exec(["gh", "api", f"{api}/pages"]))
        except GitHubError:
            self.exec(["gh", "api", "-X", "POST", f"{api}/pages", "-f", "build_type=workflow"])
            info = json.loads(self.exec(["gh", "api", f"{api}/pages"]))
            log("GitHub Pages activado en el repositorio del producto")
        if info.get("build_type") != "workflow":
            self.exec(["gh", "api", "-X", "PUT", f"{api}/pages", "-f", "build_type=workflow"])
        self.exec(["gh", "api", "-X", "PUT", f"{api}/environments/github-pages",
                   "-F", "deployment_branch_policy[protected_branches]=false",
                   "-F", "deployment_branch_policy[custom_branch_policies]=true"])  # fmt: skip
        policies = f"{api}/environments/github-pages/deployment-branch-policies"
        with contextlib.suppress(GitHubError):  # si ya estaba permitido, da error y no pasa nada
            self.exec(["gh", "api", "-X", "POST", policies, "-f", "name=dev"])
        sha = self.branch_sha("dev")

        def last_run() -> dict[str, Any] | None:
            out = self.exec(["gh", "run", "list", "-R", self.repo, "--workflow", "pages.yml", "--commit", sha,
                             "--json", "status,conclusion,url,databaseId", "-L", "1"])  # fmt: skip
            runs = json.loads(out or "[]")
            return runs[0] if runs else None

        run = last_run()
        if run is None or (run["status"] == "completed" and run["conclusion"] != "success"):
            self.exec(["gh", "workflow", "run", "pages.yml", "-R", self.repo, "--ref", "dev"])
            log("lanzado el flujo de publicación en Pages")
            previous = run["databaseId"] if run else None
            run = None
            for _ in range(15):  # el flujo lanzado tarda unos segundos en aparecer
                wait(4)
                candidate = last_run()
                if candidate and candidate["databaseId"] != previous:
                    run = candidate
                    break
        waited = 0
        while run is not None and run["status"] != "completed" and waited < wait_s:
            wait(poll_s)
            waited += poll_s
            run = last_run()
        if run is None or run["status"] != "completed":
            raise GitHubError("la publicación en Pages no ha terminado a tiempo")
        if run["conclusion"] != "success":
            raise GitHubError(f"la publicación en Pages ha fallado: {run['url']}")
        return str(
            info.get("html_url")
            or f"https://{self.repo.split('/')[0].lower()}.github.io/{self.repo.split('/')[1]}/"
        )
