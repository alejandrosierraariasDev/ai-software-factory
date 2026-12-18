"""Paso a producción (dev → main) al completar cada item. Sin personas salvo que se agote todo.

1. Condiciones previas (RELEASE-1..3): el item está en dev con la CI en verde y no hay línea parada.
2. PR `dev → main`: la CI del producto ejecuta las pruebas EXHAUSTIVAS (carga, estrés, picos,
   resistencia, regresión de rendimiento, ZAP activo, IDOR completo, humo de interfaz) y evalúa las
   gates de `main`, incluida la aceptación a ciegas del PO de cada item.
3. QE de release (otro agente, sin ver el código) lee el informe; si las gates están en verde y él
   no, decide un segundo QE con otro modelo (RELEASE-7).
4. Todo de acuerdo → merge en `main` con el commit verificado y etiqueta `release-<item>`.
   Algo en rojo → NO se sube: el cambio vuelve a pre como item de arreglo `<item>-fix`
   (si es rendimiento, además se congela dev y se avisa al Architect).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from factory.agents import outputs
from factory.agents.roles import ROLES
from factory.agents.runner import AgentCall, AgentError, AgentRunner
from factory.control_plane import rules
from factory.control_plane.registry import Registry
from factory.integrations.github import GitHubGateway, is_publication, pr_body
from factory.quality.delivery import report as delivery_report
from factory.quality.standalone_evaluator import LATENCY_NOISE_MS, RELATIVE_LATENCY, within_noise

Status = Literal["released", "failed", "blocked"]
PERF = ("stress_error_rate", "spike_p95_ms", "soak_degradation_ratio", "perf_regression_ratio",
        "load_p95_ms", "load_error_rate", "trinquete load_")  # fmt: skip


_GATE_FAIL = re.compile(r"^(\w+): no alcanza el umbral \(valor ([-+\d.eE]+)")


QE_REJECTED = "el QE de release no la aprueba"


def factory_caused(failures: tuple[str, ...] | list[str], metrics: Mapping[str, float]) -> bool:
    """¿Todo lo que paró la release es de la fábrica y ya no cuenta con las reglas vigentes? (RELEASE-10)
    Lo es la publicación en Pages (RELEASE-9) y un empeoramiento relativo de latencia dentro del ruido
    de medida (GATE-3); cualquier otro fallo es del producto."""
    if not failures:
        return False
    gates = [f for f in failures if not f.startswith("CI:")]
    # Las líneas «CI: …» del registro explican las gates en rojo; solo cuentan solas si no hay gates
    # (p. ej. un aviso de F6 «no hay referencia» junto al fallo de la resistencia, 0.42.1).
    for f in gates or failures:
        if "pages" in f.lower() or "con valores distintos en varios ficheros" in f:
            continue  # Pages (RELEASE-9) y la evidencia de la fábrica chocando con una medida (0.42.8)
        m = _GATE_FAIL.match(f)
        if m and within_noise(m.group(1), float(m.group(2)), metrics):
            continue
        return False
    return True


def qe_rejected(events: list[dict[str, Any]]) -> bool:
    """¿El último paso a producción fallido lo paró el QE de release, con las gates en verde?"""
    last = max((i for i, e in enumerate(events) if e["kind"] == "release_failed"), default=None)
    if last is None:
        return False
    if events[last]["data"].get("detail"):
        return str(events[last]["data"]["detail"]) == QE_REJECTED
    gates = [e for e in events[:last] if e["kind"] == "release_gate"]
    return bool(gates) and gates[-1].get("rule_id") == "RELEASE-7"


def release_rules(metrics: Mapping[str, float]) -> dict[str, str]:
    """Para el QE de release (0.43.1): las reglas con las que la CI dio por buenas las gates, para que no
    tome por riesgo lo que la regla vigente declara ruido de medida (FACT-9: soak 0,54 con p95 de 7 ms)."""
    rules_text = {
        "todas": "Todas las gates de producción pasaron en la CI con el plan y el evaluador vigentes.",
        "ruido_de_medida": (
            "Un empeoramiento relativo de latencia (soak_degradation_ratio, perf_regression_ratio) está"
            f" dentro del ruido si la latencia resultante sigue ≤ {LATENCY_NOISE_MS:.0f} ms de p95 (GATE-3)."
        ),
    }
    for name in RELATIVE_LATENCY:
        value = metrics.get(name)
        if value is not None and within_noise(name, value, metrics):
            rules_text[name] = (
                f"{name} = {value}: DENTRO DEL RUIDO DE MEDIDA"
                f" (load_p95_ms = {metrics.get('load_p95_ms')} ms;"
                f" con ese empeoramiento seguiría ≤ {LATENCY_NOISE_MS:.0f} ms). No es un riesgo."
            )
    return rules_text


def factory_only(evidence: Path, plan: Path) -> dict[str, float]:
    """De la evidencia de una historia, solo lo que mide la fábrica (negocio e integridad). Lo técnico lo
    vuelven a medir las fases, y si va en los dos sitios con valores distintos el evaluador lo rechaza
    (p. ej. perf_regression_ratio = 0 de la primera entrega frente a la medida de F6)."""
    data = json.loads(evidence.read_text(encoding="utf-8"))
    category = (
        {g["name"]: g["category"] for g in json.loads(plan.read_text(encoding="utf-8")).get("gates", [])}
        if plan.is_file()
        else {}
    )
    return {k: v for k, v in data.items() if category.get(k, "business") in ("business", "integrity")}


@dataclass(frozen=True)
class ReleaseResult:
    status: Status
    detail: str = ""
    failures: tuple[str, ...] = ()
    pr: str | None = None
    fix_item: str | None = None
    rule_id: str | None = None


DOCS_ATTEMPTS = 2
DOCS_PATHS = ("README.md", "docs/*")
DOCS_FILES = ("arquitectura.md", "operacion.md")
DOCS_SECTIONS = ("Qué hace", "Cómo arrancarla", "Configuración", "Dependencias externas", "Pruebas",
                 "Estructura del código", "Publicación")  # fmt: skip


def docs_problems(repo: Path) -> list[str]:
    """DOCS-1: lo que el orquestador exige a la documentación (sin opinar de su redacción)."""
    readme = repo / "README.md"
    if not readme.is_file():
        return ["falta README.md"]
    text = readme.read_text(encoding="utf-8")
    heads = {ln.lstrip("#").strip().lower() for ln in text.splitlines() if ln.startswith("## ")}
    out = [f"README.md: falta la sección «## {s}»" for s in DOCS_SECTIONS if s.lower() not in heads]
    out += [
        f"falta docs/{f}" for f in ("arquitectura.md", "operacion.md") if not (repo / "docs" / f).is_file()
    ]
    pkg = repo / "package.json"
    if pkg.is_file():
        scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
        for name in re.findall(r"npm run ([\w:-]+)", text):
            if name not in scripts:
                out.append(f"README.md: «npm run {name}» no existe en package.json")
    return out


@dataclass
class Releaser:
    registry: Registry
    github: GitHubGateway
    runner: AgentRunner
    product: str
    git: Callable[..., str]  # git en la copia gestionada del producto
    notify: Callable[[str], None] = lambda _: None
    timeout_s: int = 3 * 3600  # la prueba de resistencia dura al menos una hora
    poll_s: int = 60
    sleep: Callable[[float], None] = field(default=time.sleep)
    repo: Path | None = None  # la copia gestionada del producto (para los arreglos de la fábrica)
    _measured: dict[str, float] = field(default_factory=dict, init=False, repr=False)

    def _event(self, item: str, kind: str, d: rules.Decision | None = None, **data: Any) -> None:
        payload: dict[str, Any] = {"role": "orchestrator", "actor": "orchestrator", **data}
        if d:
            payload |= {"outcome": d.outcome, "action": d.action, "reasons": list(d.reasons)}
        self.registry.log_event(item, kind, payload, d.rule_id if d else None)

    # ------------------------------------------------------------------ pasos
    def _preconditions(self, item: str) -> rules.Decision:
        merged = any(e["kind"] == "merged" for e in self.registry.events(item))
        freeze = self.registry.active_freeze(self.product)
        fix = str((freeze or {}).get("fix_item") or "")
        if fix and any(e["kind"] == "merged" for e in self.registry.events(fix)):
            self._close_freeze(fix)  # su arreglo ya está en dev (0.42.3)
        frozen = self.registry.active_freeze(self.product) is not None
        return rules.release_gate(
            slices_total=1,
            slices_in_dev=1 if merged else 0,
            ci_green_dev=merged,  # solo se mergea en dev con la CI en verde
            main_gates_passed=True,
            release_qe="PASS",
            open_incidents=1 if frozen else 0,
        )

    def _wait(self, pr: str, head: str | None = None) -> list[dict[str, str]]:
        """Checks de la PR cuando acaban. Con `head`, solo cuentan si son de ese commit: justo después de un
        merge, GitHub aún enseña los del commit anterior (RELEASE-11, 0.42.0)."""
        waited, last = 0, None
        while True:
            fresh = head is None or self.github.pr_head(pr) == head
            checks = [c for c in self.github.checks(pr) if not is_publication(c)] if fresh else []
            done = bool(checks) and all(c["bucket"] != "pending" for c in checks)
            names = sorted(c["name"] for c in checks) if done else None
            if done and names == last:  # GIT-4 (0.42.6): la misma lista en dos lecturas seguidas
                return checks
            last = names
            if waited >= self.timeout_s:
                return [{"name": "timeout", "bucket": "fail", "link": ""}]
            self.sleep(self.poll_s)
            waited += self.poll_s

    def _qe(self, item: str, facts: Mapping[str, Any], model: str | None) -> outputs.ReleaseVerdictOutput:
        role = ROLES["qe_release"]
        res = self.runner.run(
            AgentCall(
                role=role.name,
                model=model or role.model,
                effort=role.effort,
                prompt="# Informe de la release (solo hechos)\n"
                + json.dumps(facts, ensure_ascii=False, indent=2),
                output_model=role.output_model,
                system_prompt=role.system_prompt(),
                allowed_tools=(),
                disallowed_tools=role.disallowed_tools,
            )
        )
        self._event(
            item, "agent_call", role="qe_release", session=res.session_id, model=res.model, usage=res.usage
        )
        assert isinstance(res.output, outputs.ReleaseVerdictOutput)
        return res.output

    def _fail(
        self, item: str, pr: str | None, detail: str, failures: list[str], rule_id: str
    ) -> ReleaseResult:
        attempt = 1 + sum(1 for e in self.registry.events(item) if e["kind"] == "release_failed")
        fix = f"{item}-fix{attempt}"
        perf = [f for f in failures if f.startswith(PERF)]
        if perf:
            if self.registry.active_freeze(
                self.product
            ):  # la línea ya estaba parada: la reabre el nuevo arreglo
                self.registry.close_freeze(self.product, closed_by=f"{fix} (relevo)")
            self.registry.open_freeze(self.product, rule_id="RATCHET-1", reason="; ".join(perf), fix_item=fix)
            self._event(item, "stop_the_line", reason=perf, fix_item=fix)
            self._event(item, "architect_notified", reason=perf)
        measured, self._measured = self._measured, {}
        self._event(item, "release_failed", pr=pr, failures=failures[:50], fix_item=fix, metrics=measured,
                    detail=detail)  # fmt: skip
        self.notify(f"No sube a producción: {detail}. Vuelve a pre como {fix}.")
        return ReleaseResult("failed", detail, tuple(failures), pr, fix, rule_id)

    # ------------------------------------------------------------------ arreglo de la fábrica
    def _tidy(self, item: str) -> None:
        """Lo que queda abierto de una historia ya en producción se cierra (0.43.0)."""
        try:
            closed = self.github.close_stale_fixes(item)
        except Exception:  # noqa: BLE001 - recoger no puede tumbar una release ya hecha
            return
        if closed:
            self._event(item, "stale_fixes_closed", prs=closed)

    def _close_freeze(self, fix: str) -> None:
        """El arreglo que abrió la parada de línea la cierra al quedar en dev (0.42.3: también cuando
        RELEASE-12 lo da por hecho)."""
        freeze = self.registry.active_freeze(self.product)
        if freeze and freeze.get("fix_item") == fix:
            self.registry.close_freeze(self.product, closed_by=fix)

    def factory_fix(self, item: str, fix: str, failures: tuple[str, ...]) -> bool:
        """RELEASE-10: si la release falló solo por causas de la fábrica que ya están arregladas, el arreglo
        no va al Developer (no puede tocar qa/ ni .github/ ni medir el ruido): el orquestador lleva a dev
        los ficheros vigentes de la fábrica en `feature/<fix>` y se repite la release. Si algo falla, el
        arreglo sigue el camino normal."""
        if self.repo is None:
            return False
        events = self.registry.events(item)
        fails = [e for e in events if e["kind"] == "release_failed"]
        pr = str(fails[-1]["data"].get("pr") or "") if fails else ""
        if pr and qe_rejected(events):
            # RELEASE-14 (0.43.1): la CI estaba en verde y lo paró el QE de release. No hay código que
            # cambiar: se repite el paso a producción con las reglas vigentes (el QE las recibe).
            self.git("fetch", "--prune", "origin")
            checks = self._wait(pr, self.git("rev-parse", "origin/dev"))
            if not [c for c in checks if c["bucket"] not in ("pass", "skipping")]:
                why = ("rechazo del QE de release con la CI en verde: se repite con las reglas vigentes",)
                self._event(item, "factory_fix", rules.Decision("allow", "factory_fix", "RELEASE-14", why),
                            fix_item=fix, pr=pr)  # fmt: skip
                self.registry.log_event(fix, "merged", {"role": "orchestrator", "pr": pr})
                self._close_freeze(fix)
                return True
        metrics: dict[str, float] = dict(fails[-1]["data"].get("metrics") or {}) if fails else {}
        # sin medidas (antes de 0.42.0) o con solo el nombre del check en rojo, sin su porqué (antes de
        # 0.42.9): se vuelve a leer la CI de la release
        if pr and (not metrics or not any(":" in f for f in failures)):
            # RELEASE-12 (0.42.2): si esa CI aún corre, se espera; si acaba en verde, no hay nada que
            # arreglar (el fallo venía de leer checks antiguos) y se repite el paso a producción.
            self.git("fetch", "--prune", "origin")
            checks = self._wait(pr, self.git("rev-parse", "origin/dev"))
            if not [c for c in checks if c["bucket"] not in ("pass", "skipping")]:
                d = rules.Decision(
                    "allow", "factory_fix", "RELEASE-12", ("la CI de la release ya está en verde",)
                )
                self._event(item, "factory_fix", d, fix_item=fix, pr=pr)
                self.registry.log_event(fix, "merged", {"role": "orchestrator", "pr": pr})
                self._close_freeze(fix)
                return True
            metrics = self.github.gate_metrics([{**c, "bucket": "pass"} for c in checks])
            failures = (
                tuple(
                    self.github.failed_gates([c for c in checks if c["bucket"] not in ("pass", "skipping")])
                )
                or failures
            )
        if not factory_caused(failures, metrics):
            return False
        from factory.product_template import refresh_managed_files

        branch = f"feature/{fix}"
        self.git("fetch", "--prune", "origin")
        self.git("checkout", "-B", branch, "origin/dev")
        refresh_managed_files(self.repo, self.product)
        evidence = self.repo / "qa" / "evidence" / f"{item}.json"
        if evidence.is_file():  # el mismo código ya verificado: su evidencia de negocio vale para el arreglo
            evidence.with_name(f"{fix}.json").write_text(
                json.dumps(factory_only(evidence, self.repo / "qa" / "gates.json"), indent=2, sort_keys=True)
                + "\n"
            )
        self.git("add", "-A")
        self.git("commit", "--allow-empty", "-m",
                 f"{fix}: ficheros de la fábrica al día (RELEASE-10)\n\nFactory-Role: orchestrator\n"
                 f"Factory-Item: {fix}")  # fmt: skip
        self.github.push_branch(str(self.repo), branch, item=fix)
        body = pr_body(fix, "La release falló por causas de la fábrica ya arregladas.", [])
        fix_pr = self.github.find_pr(branch, "dev") or self.github.open_pr(
            branch, "dev", f"{fix}: fábrica", body
        )
        checks = self._wait(fix_pr, self.git("rev-parse", branch))
        red = [c["name"] for c in checks if c["bucket"] not in ("pass", "skipping")]
        d = rules.Decision("allow" if not red else "deny", "factory_fix", "RELEASE-10", tuple(red[:10]))
        self._event(item, "factory_fix", d, fix_item=fix, pr=fix_pr)
        if red:
            return False
        self.github.merge(fix_pr, branch, "dev", head_sha=self.git("rev-parse", branch), gate_allows=True)
        self.registry.log_event(fix, "merged", {"role": "orchestrator", "pr": fix_pr})
        self._close_freeze(fix)
        self.notify(f"Arreglo de la fábrica en dev ({fix}); se repite el paso a producción.")
        return True

    # ------------------------------------------------------------------ documentación (DOCS-1, 0.59.0)
    def document(self, item: str) -> str | None:
        """Antes de subir la historia completa a pro, el Developer escribe el README y docs/ en
        `feature/<item>-docs`; el orquestador lo comprueba y lo lleva a dev con la CI en verde.
        Devuelve None si está hecho (o no aplica) y el motivo si no se pudo."""
        if self.repo is None or any(e["kind"] == "docs_merged" for e in self.registry.events(item)):
            return None
        from factory.agents.outputs import DeveloperOutput

        docs = f"{item}-docs"
        branch = f"feature/{docs}"
        self.git("fetch", "--prune", "origin")
        self.git("checkout", "-B", branch, "origin/dev")
        role = ROLES["developer_docs"]
        problems: list[str] = []
        for _ in range(DOCS_ATTEMPTS):
            prompt = f"# Historia que pasa a producción\n{item}\n"
            if problems:
                prompt += "\n# Tu documentación anterior no pasó la comprobación; corrige esto\n" + "\n".join(
                    f"- {p}" for p in problems
                )
            res = self.runner.run(
                AgentCall(role=role.name, model=role.model, effort=role.effort, prompt=prompt,
                          output_model=role.output_model, system_prompt=role.system_prompt(),
                          allowed_tools=role.allowed_tools, disallowed_tools=role.disallowed_tools,
                          cwd=self.repo, write_allowed_paths=DOCS_PATHS, timeout_s=role.timeout_s)
            )  # fmt: skip
            self._event(
                item, "agent_call", role=role.name, session=res.session_id, model=res.model, usage=res.usage
            )
            assert isinstance(res.output, DeveloperOutput)
            problems = docs_problems(self.repo)
            if not problems:
                break
        if problems:
            d = rules.Decision("deny", "escalate", "DOCS-1", tuple(problems))
            self._event(item, "docs_failed", d)
            return "documentación incompleta: " + "; ".join(problems)
        return self._to_dev(
            item, docs, keep=("README.md", "docs/"), title="documentación",
            message="README y documentación del producto (DOCS-1)", role="developer", rule="DOCS-1",
            done="docs_merged", failed="docs_failed",
            note="Documentación del producto en dev (README y docs/)",
        )  # fmt: skip

    def _to_dev(
        self, item: str, name: str, *, keep: tuple[str, ...], title: str, message: str, role: str, rule: str,
        done: str, failed: str, note: str,
    ) -> str | None:  # fmt: skip
        """Lleva a dev lo que un agente dejó en `feature/<name>` dentro de `keep` (lo demás se deshace), con
        la CI en verde. Devuelve None si está hecho y el motivo si no se pudo."""
        branch = f"feature/{name}"
        # 0.66.0: nombres sin interpretar `status --porcelain` (el `strip()` de la salida se comía la primera
        # letra: «EADME.md» y el paso a producción de FACT-1 se cayó).
        tracked = [f for f in self.git("diff", "--name-only", "HEAD").splitlines()
                   if f and not f.startswith(keep)]  # fmt: skip
        loose = [f for f in self.git("ls-files", "--others", "--exclude-standard").splitlines()
                 if f and not f.startswith(keep)]  # fmt: skip
        if tracked:
            self.git("checkout", "HEAD", "--", *tracked)
        for f in loose:
            (self.repo / f).unlink(missing_ok=True)  # type: ignore[operator]
        paths = [k.rstrip("/") for k in keep]
        if not self.git("status", "--porcelain", "--", *paths):
            self._event(item, done, rules.Decision("allow", title, rule, ("ya estaba al día",)))
            return None
        assert self.repo is not None
        evidence = sorted((self.repo / "qa" / "evidence").glob("*.json"))
        if evidence:  # el mismo código ya verificado: su evidencia de negocio vale para este cambio
            (self.repo / "qa" / "evidence" / f"{name}.json").write_text(
                json.dumps(
                    factory_only(evidence[-1], self.repo / "qa" / "gates.json"), indent=2, sort_keys=True
                )
                + "\n"
            )
        present = [p for p in paths if (self.repo / p).exists()]
        self.git("add", *present, *(["qa/evidence"] if evidence else []))
        self.git("commit", "-m", f"{name}: {message}\n\nFactory-Role: {role}\nFactory-Item: {name}")
        self.github.push_branch(str(self.repo), branch, item=name)
        body = pr_body(name, f"{message[:1].upper()}{message[1:]} antes del paso a producción.", [])
        pr = self.github.find_pr(branch, "dev") or self.github.open_pr(
            branch, "dev", f"{name}: {title}", body
        )
        checks = self._wait(pr, self.git("rev-parse", branch))
        red = [c["name"] for c in checks if c["bucket"] not in ("pass", "skipping")]
        d = rules.Decision("allow" if not red else "deny", title, rule, tuple(red[:10]))
        if red:
            self._event(item, failed, d, pr=pr)
            return f"la CI de {title} está en rojo: " + ", ".join(red[:5])
        self.github.merge(pr, branch, "dev", head_sha=self.git("rev-parse", branch), gate_allows=True)
        self._event(item, done, d, pr=pr)
        self.notify(f"{note}. PR: {pr}")
        return None

    def size(self, item: str) -> str | None:
        """SIZE-1 (0.68.0): antes de las pruebas de producción, el Arquitecto y el QE estiman el tamaño del
        producto (S, M, L, XL; si no coinciden, el mayor) y F6 lee de ahí sus duraciones. FACT-1 (una web
        pequeña) pasaba más de 1 h 30 min de rendimiento como un producto grande."""
        if self.repo is None or any(e["kind"] == "size_merged" for e in self.registry.events(item)):
            return None
        from factory.agents.outputs import HarnessOutput, SizeOutput
        from factory.quality import sizes

        name = f"{item}-size"
        self.git("fetch", "--prune", "origin")
        self.git("checkout", "-B", f"feature/{name}", "origin/dev")
        target = self.repo / sizes.SIZE_FILE
        if not target.is_file():
            votes: dict[str, dict[str, str]] = {}
            for who in ("architect_size", "qe_size"):
                res = self._agent(item, who, f"# Producto que pasa a producción\n{item}\n", write=())
                assert isinstance(res, SizeOutput)
                votes[who.split("_")[0]] = {"size": res.size, "why": res.why}
            size = sizes.bigger(votes["architect"]["size"], votes["qe"]["size"])
            target.write_text(json.dumps({"size": size, **votes}, indent=2, ensure_ascii=False) + "\n")
            why = (f"Arquitecto {votes['architect']['size']}, QE {votes['qe']['size']}: {size}",)
            self._event(item, "product_size", rules.Decision("allow", "size", "SIZE-1", why), size=size)
        fixed: list[str] = []
        for _ in range(2):
            fixed = [str(f.relative_to(self.repo)) for f in sorted(self.repo.glob("qa/phases/*/F6.sh"))
                     if sizes.ENV_IN_F6 not in f.read_text(encoding="utf-8")]  # fmt: skip
            if not fixed:
                break
            prompt = (
                "Adapta F6 (rendimiento) para que sus duraciones salgan de las variables que exporta "
                "qa/run-phases.sh según el tamaño del producto, con el valor actual como respaldo (mira "
                "«Duración del rendimiento» en tus instrucciones). No cambies umbrales, métricas ni el "
                f"método de medida: solo de dónde salen las duraciones.\n\nFicheros: {fixed}"
            )
            res = self._agent(item, "qe_harness", prompt, write=("qa/phases/*",))
            assert isinstance(res, HarnessOutput)
        if fixed:
            d = rules.Decision("deny", "escalate", "SIZE-1", tuple(f"{f}: duraciones fijas" for f in fixed))
            self._event(item, "size_failed", d)
            return "F6 sigue con las duraciones fijas: " + ", ".join(fixed)
        return self._to_dev(
            item, name, keep=(sizes.SIZE_FILE, "qa/phases/"), title="tamaño del producto",
            message="tamaño del producto y duración del rendimiento (SIZE-1)", role="qe", rule="SIZE-1",
            done="size_merged", failed="size_failed", note="Tamaño del producto en dev",
        )  # fmt: skip

    def _agent(self, item: str, name: str, prompt: str, *, write: tuple[str, ...]) -> Any:
        role = ROLES[name]
        res = self.runner.run(
            AgentCall(role=role.name, model=role.model, effort=role.effort, prompt=prompt,
                      output_model=role.output_model, system_prompt=role.system_prompt(),
                      allowed_tools=role.allowed_tools, disallowed_tools=role.disallowed_tools,
                      cwd=self.repo, write_allowed_paths=write, timeout_s=role.timeout_s)
        )  # fmt: skip
        self._event(
            item, "agent_call", role=role.name, session=res.session_id, model=res.model, usage=res.usage
        )
        return res.output

    # ------------------------------------------------------------------ release
    def release(self, item: str) -> ReleaseResult:
        pre = self._preconditions(item)
        if pre.outcome != "allow":
            self._event(item, "release_blocked", pre)
            return ReleaseResult("blocked", "; ".join(pre.reasons), rule_id=pre.rule_id)
        if why := self.size(item):
            return ReleaseResult("blocked", why, rule_id="SIZE-1")
        if why := self.document(item):
            return ReleaseResult("blocked", why, rule_id="DOCS-1")
        self.git("fetch", "--prune", "origin")
        head = self.git("rev-parse", "origin/dev")
        if self.git("merge-base", "origin/dev", "origin/main") == head:
            # RELEASE-13 (0.42.4): dev ya está entero en main (la PR de release se fusionó fuera de la
            # fábrica, con su CI en verde): no hay nada que subir, solo dejar constancia.
            d = rules.Decision("allow", "release", "RELEASE-13", ("dev ya está en main",))
            self.github.tag(f"release-{item}", self.github.branch_sha("main"))
            self._event(item, "released", d, sha=head)
            self._tidy(item)
            self.notify("En producción (main): dev ya estaba fusionada en main.")
            return ReleaseResult("released", rule_id=d.rule_id)
        body = pr_body(f"Release {item}", "Paso de pre (dev) a pro (main).", self.registry.events(item))
        pr = self.github.find_pr("dev", "main") or self.github.open_pr("dev", "main", f"Release {item}", body)
        self._event(item, "release_started", pr=pr, sha=head)
        checks = self._wait(pr, head)
        failed = [c for c in checks if c["bucket"] not in ("pass", "skipping")]
        if failed:
            failures = self.github.failed_gates(failed) or [c["name"] for c in failed]
            # las medidas de esta CI, también las de las fases en rojo (para RELEASE-10)
            self._measured = self.github.gate_metrics([{**c, "bucket": "pass"} for c in checks])
            d = rules.release_gate(slices_total=1, slices_in_dev=1, ci_green_dev=True,
                                   main_gates_passed=False, release_qe=None)  # fmt: skip
            self._event(item, "release_gate", d, failures=failures[:50])
            return self._fail(item, pr, "gates de producción en rojo", failures, d.rule_id)

        metrics = self.github.gate_metrics(checks)
        started = next((e["at"] for e in self.registry.events(item)), "")
        deferred = [  # SKIP-2 (0.72.0): lo que no se pudo medir en dev se juzga aquí
            {"parte": e["item"], "pruebas": e["data"].get("tests", [])}
            for e in self.registry.events_of_kind("deferred_to_release", since=started)
        ]
        facts = {
            "pendiente_de_comprobar_en_pro": deferred,
            "gates_de_produccion": metrics,
            "umbrales_y_reglas": release_rules(metrics),
            "entrega": delivery_report(
                item, self.registry.events(item), pipeline_metrics=metrics
            ).model_dump(),
        }
        try:
            first = self._qe(item, facts, None)
            d = rules.release_gate(slices_total=1, slices_in_dev=1, ci_green_dev=True,
                                   main_gates_passed=True, release_qe=first.recommendation)  # fmt: skip
            findings = list(first.findings)
            if d.action == "second_verification":
                self._event(item, "release_gate", d)
                second = self._qe(
                    item, facts, rules.FABLE
                )  # FABLE_EXCEPTIONS: qe_release_2  # otro modelo, sin ver al primero
                findings += second.findings
                if second.recommendation == "PASS":
                    d = rules.Decision("allow", "release", "RELEASE-6", ("segundo QE a favor",))
                else:
                    d = rules.Decision("deny", "remediate", "RELEASE-7", ("los dos QE de release en contra",))
        except AgentError as exc:
            d = rules.Decision("escalate", "escalate", "RELEASE-8", (f"QE de release no disponible: {exc}",))
            findings = []
        self._event(item, "release_gate", d, findings=findings[:50])
        if d.outcome == "escalate":
            self.notify(f"La release necesita a una persona: {'; '.join(d.reasons)}")
            return ReleaseResult("blocked", "; ".join(d.reasons), pr=pr, rule_id=d.rule_id)
        if d.outcome != "allow":
            return self._fail(item, pr, QE_REJECTED, findings, d.rule_id)

        self.github.merge(pr, "dev", "main", head_sha=head, gate_allows=True)
        self.github.tag(f"release-{item}", self.github.branch_sha("main"))
        self._event(item, "released", pr=pr, sha=head)
        self._tidy(item)
        self.notify(f"En producción (main). PR: {pr}")
        return ReleaseResult("released", pr=pr, rule_id=d.rule_id)


@dataclass(frozen=True)
class Progress:
    """Dónde va un item en su camino a producción, leído del registro (para retomarlo tras una pausa)."""

    current: str  # el item o su arreglo en curso
    failures: tuple[str, ...] = ()
    releases_failed: int = 0
    current_merged: bool = False
    released: bool = False


def release_progress(registry: Registry, item: str) -> Progress:
    events = registry.events(item)
    if any(e["kind"] == "released" for e in events):
        return Progress(item, released=True)
    fails = [e for e in events if e["kind"] == "release_failed"]
    current = str(fails[-1]["data"].get("fix_item") or item) if fails else item
    failures = tuple(fails[-1]["data"].get("failures", [])) if fails else ()
    merged = any(e["kind"] == "merged" for e in registry.events(current))
    # RELEASE-8 (0.38.0): una versión nueva de la fábrica da un cupo nuevo de arreglos (como RESUME-1),
    # sin perder en qué arreglo iba.
    blocked = [i for i, e in enumerate(events) if e["kind"] == "build_escalated"]
    since = sum(
        1 for i, e in enumerate(events) if e["kind"] == "release_failed" and i > (blocked or [-1])[-1]
    )
    return Progress(current, failures, since, merged)


def _fix_sources(
    item: str, sources: dict[str, str], failures: tuple[str, ...], detail: str
) -> dict[str, str]:
    text = "\n".join(f"- {f}" for f in failures) or detail
    return {
        **sources,
        f"release://{item}": (
            f"La release de {item} no puede subir a producción. Fallos medidos por la CI y el QE "
            f"de release (deben quedar resueltos sin romper nada de lo anterior):\n{text}\n"
        ),
    }


def run_with_release(
    item: str,
    sources: dict[str, str],
    *,
    run_slice: Callable[[str, dict[str, str]], str],
    release: Callable[[str], ReleaseResult],
    max_fixes: int = 2,
    progress: Progress | None = None,
    factory_fix: Callable[[str, str, tuple[str, ...]], bool] | None = None,
) -> tuple[str, list[ReleaseResult]]:
    """Item completo: pre (dev) y, si entra, pro (main). Si la release falla, la fábrica abre sola el
    item de arreglo con los fallos como fuente y lo vuelve a intentar; escala si se agotan los arreglos.
    Con `progress` retoma donde se quedó (sin repetir lo que ya está en dev ni abrir arreglos de más)."""
    p = progress or Progress(item)
    history: list[ReleaseResult] = []
    if p.released:
        return "released", history
    current, merged, failed = p.current, p.current_merged, p.releases_failed
    current_sources = sources if current == item else _fix_sources(item, sources, p.failures, "")
    failures = p.failures
    while failed <= max_fixes:
        if not merged:
            by_factory = current != item and factory_fix is not None and factory_fix(item, current, failures)
            if not by_factory and run_slice(current, current_sources) != "merged":
                return "escalated", history
        merged = False
        result = release(item)
        history.append(result)
        if result.status == "released":
            return "released", history
        if result.status == "blocked" or result.fix_item is None:
            return "escalated", history
        failed += 1
        current, failures = result.fix_item, result.failures
        current_sources = _fix_sources(item, sources, result.failures, result.detail)
    return "escalated", history
