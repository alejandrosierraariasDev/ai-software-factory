"""Línea de órdenes de la fábrica (`factory --help` para verlas todas)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from importlib.metadata import version as pkg_version
from pathlib import Path
from typing import TYPE_CHECKING, Any

from factory.settings import Settings, config_file, load_dotenv

if TYPE_CHECKING:
    from factory.control_plane.release import Releaser, ReleaseResult


def _methodology_version() -> str:
    from factory.version import methodology_version

    return methodology_version()


def cmd_version(_: argparse.Namespace) -> int:
    print(f"factory {pkg_version('factory')} · metodología {_methodology_version()}")
    return 0


def _check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  {'✔' if ok else '✘'} {name}{f' — {detail}' if detail else ''}")
    return ok


def cmd_doctor(_: argparse.Namespace) -> int:
    s = Settings.load()
    print("Herramientas")
    ok = _check("git", shutil.which("git") is not None)
    ok &= _check("claude (Claude Code)", shutil.which(s.claude_bin) is not None, s.claude_bin)
    if s.runner == "docker":
        has_docker = shutil.which("docker") is not None
        ok &= _check("docker", has_docker)
        if has_docker:
            img = subprocess.run(
                ["docker", "image", "inspect", s.agent_image], capture_output=True, check=False
            )
            ok &= _check(
                f"imagen {s.agent_image}",
                img.returncode == 0,
                "" if img.returncode == 0 else "constrúyela con: make agent-image",
            )
            qe = subprocess.run(["docker", "image", "inspect", s.qe_image], capture_output=True, check=False)
            ok &= _check(
                f"imagen {s.qe_image} (tests ocultos de caja negra)",
                qe.returncode == 0,
                "" if qe.returncode == 0 else "constrúyela con: make qe-image",
            )
        cred = Path.home() / ".claude" / ".credentials.json"
        ok &= _check(
            "credenciales de Claude Code", cred.is_file(), "" if cred.is_file() else "ejecuta: claude login"
        )
    gh = shutil.which("gh") is not None
    _check("gh (GitHub CLI)", gh, "" if gh else "opcional: necesario para PR y merges remotos")
    print("Configuración")
    _check("runner", True, s.runner)
    from factory.products import ProductStore

    products = ProductStore(s.home).all()
    _check(
        "productos registrados",
        bool(products),
        ", ".join(f"{p.name} ({', '.join(p.stacks) or 'sin stack'})" for p in products)
        or "da uno de alta con: factory product add <nombre>",
    )
    for gap in s.missing():
        _check(gap, False, "pendiente (la fábrica funciona en local sin ello)")
    return 0 if ok else 1


def cmd_demo(_: argparse.Namespace) -> int:
    from factory.demo import run_demo

    status, table = run_demo()
    print(table)
    print(f"\nResultado: {status}")
    return 0 if status == "merged" else 1


# TIME-1 (0.73.0): el paso de la cola en `.github/workflows/fabrica.yml` tiene `timeout-minutes: 330`. No se
# empieza ninguna llamada a un agente que pudiera acabar después de este minuto de la vuelta (margen para
# guardar la rama y el estado).
HARD_STOP_MIN = 320
DEADLINE_ENV = "FACTORY_DEADLINE"


def _runner(s: Settings):  # type: ignore[no-untyped-def]
    from factory.agents.runner import ClaudeCodeRunner, DeadlineRunner, DockerClaudeRunner

    if s.runner == "docker":
        runner: ClaudeCodeRunner = DockerClaudeRunner(s.agent_image)
    elif s.runner == "local":
        runner = ClaudeCodeRunner(s.claude_bin)
    else:
        raise SystemExit("FACTORY_RUNNER=fake solo sirve para `factory demo` y los tests")
    if deadline := os.environ.get(DEADLINE_ENV):
        return DeadlineRunner(runner, float(deadline))
    return runner


def _sources(
    args: argparse.Namespace, s: Settings, jira_project: str | None
) -> tuple[dict[str, str], object]:
    """Fuentes autorizadas: una carpeta de textos o el ticket de Jira (leído en nombre del PO)."""
    if args.sources:
        files = sorted(p for p in Path(args.sources).iterdir() if p.is_file())
        return {f"file://{p.name}": p.read_text(encoding="utf-8") for p in files}, None
    if not (s.jira_ready() and jira_project):
        raise SystemExit("Sin --sources hace falta Jira configurado (.env) y el proyecto del producto")
    from factory.integrations.jira import JiraGateway, issue_sources

    jira = JiraGateway(site=s.jira_site, email=s.jira_email, api_token=s.jira_api_token, project=jira_project)
    return issue_sources(jira.get_issue("po", args.item)), jira


class _Session:
    """Todo lo necesario para trabajar sobre un producto (lo comparten `run` y `release`)."""

    def __init__(self, args: argparse.Namespace, *, need_sources: bool) -> None:
        self.last_reason = ""  # motivo del último escalado (lo comenta la cola en el ticket)
        from factory.control_plane.registry import Registry
        from factory.integrations.github import GitHubGateway
        from factory.products import ProductStore, sync_clone

        self.args = args
        self.settings = s = Settings.load()
        self.store = ProductStore(s.home)
        self.product = self.store.get(args.product)
        self.sources: dict[str, str] = {}
        self.jira: object = None
        if need_sources:
            self.sources, self.jira = _sources(args, s, self.product.jira_project)
            if not self.sources or not any(v.strip() for v in self.sources.values()):
                raise SystemExit("Las fuentes están vacías: no hay nada que construir")
        elif s.jira_ready() and self.product.jira_project:
            from factory.integrations.jira import JiraGateway

            self.jira = JiraGateway(s.jira_site, s.jira_email, s.jira_api_token, self.product.jira_project)
        from factory.control_plane.convlog import ConversationLog

        self.convlog = getattr(args, "convlog", None) or ConversationLog(s.home)
        self.board = getattr(args, "board", None)  # el tablero de Jira (solo en la cola)
        self.slot = int(getattr(args, "slot", 0) or 0)  # PAR-1: copia propia si trabaja en paralelo
        self.repo = sync_clone(self.store, self.product, slot=self.slot)
        s.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry = Registry(s.db_path)
        self.github = GitHubGateway(self.product.github_repo)

    def notify(self, text: str) -> None:
        """Avisos del orquestador: al registro de conversaciones, nunca a Jira (0.26.0)."""
        self.convlog.note(self.args.item, text)

    def run_slice(self, item: str, sources: dict[str, str]) -> str:
        from factory.cloud import MUTATION_CACHE
        from factory.control_plane.publisher import GitHubPublisher, LocalPublisher, Publisher
        from factory.control_plane.workflow import Factory, SliceConfig
        from factory.products import sync_clone
        from factory.quality.container_harness import ContainerHarness
        from factory.workspace import GitWorkspace

        product = self.store.get(self.product.name)  # el stack puede haberse fijado en el item anterior
        sync_clone(self.store, product, slot=self.slot)
        harness = ContainerHarness(qe_image=self.settings.qe_image)
        ws = GitWorkspace(self.repo, self.store.hidden_dir(product.name, item), sources, harness=harness)
        publisher: Publisher = LocalPublisher(ws) if self.args.local else GitHubPublisher(ws, self.github)

        def on_stack(stacks: list[str], paths: list[str]) -> None:
            self.store.update(product.name, stacks=stacks, allowed_paths=paths)

        mutation_cache = self.store.home / MUTATION_CACHE / product.name
        self.github.mutation_cache = mutation_cache  # INCR-2 (0.164.0): la CI deja ahí lo que ya probó
        config = SliceConfig(
            item=item,
            product=product.name,
            allowed_paths=tuple(product.allowed_paths),
            # Manda el repositorio (dev): el stack solo cuenta si su item llegó a integrarse.
            needs_stack=not (self.repo / "qa" / "stack.json").is_file(),
            preflight=True,  # PRE-1 (0.56.0)
            mutation_cache=mutation_cache,  # INCR-1 (0.162.0)
            mutation_seed=self.github.seed_mutation,  # INCR-2 (0.164.0)
            green_fast=True,  # GREEN-1 (0.173.0, decisión de la persona)
            gdd=product.gdd,  # 0.131.0: medidas de gdd, solo en los productos que las tengan activadas
            protected=tuple(product.protected_paths),  # ZONE-1 (0.135.0)
            domain=product.domain,  # DOMAIN-1 (0.136.0)
        )
        import sqlite3

        from langgraph.checkpoint.sqlite import SqliteSaver

        db = sqlite3.connect(self.settings.home / "checkpoints.db", check_same_thread=False, timeout=60)
        saver = SqliteSaver(db)
        board, convlog = self.board, self.convlog

        def on_role(role: str) -> None:
            if board is not None:
                board.role(item, role)

        def on_progress(pct: int, note: str) -> None:
            if board is not None:
                board.progress(item, pct, note)

        def conversation(role: str, model: str, prompt: str, output: object, error: str | None) -> None:
            if error is None:
                convlog.agent(item, role, model, prompt, output)
            else:
                convlog.failure(item, role, model, prompt, error)

        try:
            final = Factory(
                _runner(self.settings), self.registry, ws, config,
                publisher=publisher, on_stack=on_stack, notify=self.notify,
                on_role=on_role, on_progress=on_progress, conversation=conversation,
            ).run(checkpointer=saver)  # fmt: skip
        except BaseException:  # cupo, corte de GitHub o error: lo ya hecho queda en GitHub para seguir
            try:
                ws.save_feature(item)
            except Exception as exc:  # noqa: BLE001 - no tapar el error original
                print(f"{item}: no se pudo guardar la rama ({exc})")
            raise
        self.last_reason = str(final.get("escalation_reason") or "")
        if final["status"] == "escalated":
            print(f"{item}: escalado — {self.last_reason}")
        return str(final["status"])

    def releaser(self) -> Releaser:
        from factory.control_plane.release import Releaser

        def git(*a: str) -> str:
            return subprocess.run(
                ["git", "-C", str(self.repo), *a],
                capture_output=True,
                text=True,
                errors="replace",
                check=True,
            ).stdout.strip()

        return Releaser(
            self.registry, self.github, _runner(self.settings), self.product.name, git, notify=self.notify,
            repo=self.repo,
        )  # fmt: skip


def cmd_run(args: argparse.Namespace) -> int:
    from factory.control_plane.identity import audit_table
    from factory.control_plane.release import run_with_release

    session = _Session(args, need_sources=True)
    if args.local or args.no_release:
        status = session.run_slice(args.item, session.sources)
        history: list[ReleaseResult] = []
    else:
        status, history = run_with_release(
            args.item, session.sources, run_slice=session.run_slice, release=session.releaser().release
        )
    print(audit_table(session.registry.events(args.item)))
    for r in history:
        print(f"release: {r.status} {r.detail} {r.fix_item or ''}".rstrip())
    print(f"\nResultado: {status}")
    return 0 if status in ("released", "merged") else 2


def cmd_release(args: argparse.Namespace) -> int:
    session = _Session(args, need_sources=False)
    result = session.releaser().release(args.item)
    print(f"Release de {args.item}: {result.status} {result.detail}".rstrip())
    for f in result.failures:
        print(f"  - {f}")
    if result.fix_item:
        fix = f"factory run --product {args.product} --item {result.fix_item}"
        print(f"Vuelve a pre: lanza el arreglo con `{fix}`")
    return 0 if result.status == "released" else 2


def _jira_for(product_name: str | None) -> tuple[Settings, object, str]:
    """Pasarela de Jira del producto (si no se indica y solo hay uno con Jira, ese)."""
    from factory.integrations.jira import JiraGateway
    from factory.products import ProductStore

    s = Settings.load()
    if not s.jira_ready():
        raise SystemExit("Falta Jira en la configuración (.env): JIRA_SITE, JIRA_EMAIL y JIRA_API_TOKEN")
    store = ProductStore(s.home)
    candidates = [p for p in store.all() if p.jira_project and (product_name in (None, p.name))]
    if not candidates:
        raise SystemExit("No hay ningún producto con proyecto de Jira (factory product set-jira …)")
    if len(candidates) > 1:
        raise SystemExit("Hay varios productos: indica cuál con --product")
    p = candidates[0]
    return s, JiraGateway(s.jira_site, s.jira_email, s.jira_api_token, str(p.jira_project)), p.name


def delivery_figures(registry: object, key: str) -> dict[str, object]:
    """Entrega: cifras de una historia a partir del registro (las calcula el orquestador, sin IA)."""
    from collections import Counter

    from factory.quality import gate_figures

    events = registry.events(key)  # type: ignore[attr-defined]
    agent = [e["data"] for e in events if e["kind"] == "agent_call"]
    calls = Counter(d.get("role") for d in agent)
    tokens: Counter[str] = Counter()
    minutes: dict[str, float] = {}
    cost = 0.0
    for d in agent:  # 0.70.0 (LEARN-1): dónde se van los tokens y el tiempo
        u, role = d.get("usage") or {}, d.get("role")
        tokens[role] += sum(int(u.get(k) or 0) for k in ("tokens_in", "tokens_cache", "tokens_out"))
        minutes[role] = minutes.get(role, 0.0) + float(u.get("seconds") or 0) / 60
        cost += float(u.get("cost_usd") or 0)
    return {
        "llamadas_a_agentes": sum(calls.values()),
        "por_agente": dict(calls.most_common()),
        "tokens_por_agente": {r: n for r, n in tokens.most_common() if n},
        "minutos_por_agente": {r: round(m, 1) for r, m in sorted(minutes.items(), key=lambda x: -x[1]) if m},
        "coste_usd": round(cost, 2),
        "rondas_de_especificacion": sum(1 for e in events if e["kind"] == "spec_gate"),
        "vueltas_al_developer": sum(1 for e in events if e["kind"] == "remediation"),
        "verificaciones": calls.get("qe_verifier", 0),
        "fallos_de_agente": sum(1 for e in events if e["kind"] == "exception"),
        "comprobaciones": gate_figures.figures(gate_figures.runs_of(events)),  # GATE-FIG-1 (0.131.0)
        "zonas": gate_figures.zones(  # ZONE-1 (0.135.0): de todo el producto, no solo de esta historia
            [e["data"] for e in getattr(registry, "events_of_kind", lambda _k: [])("zone_change")]
        ),
        "bloqueos_por_causa": dict(
            Counter(block_cause(str(e["data"].get("reason", ""))) for e in events if e["kind"] == "escalated")
        ),
    }


# 0.84.0 (LEARN-3): el análisis de cada generación lo calcula la fábrica, no se hace a mano.
# BLOCK-1 (0.95.0): la clave «QE» contaba como «pruebas del QE» todo motivo que nombrara al QE, también
# «el QE pide escalar» (el código no pasa la verificación): 45 de 85 bloqueos mal contados. Ahora se mira
# solo el motivo de la fábrica (no lo que añade el Arquitecto al escalar) y con claves precisas.
BLOCK_CAUSES = (
    ("no respondió en", "agente sin responder"),
    ("terminó con 139", "agente caído"),
    ("api_error_status=429", "cupo de Claude"),
    ("terminó con", "agente caído"),
    ("Sin salida estructurada", "salida no válida"),
    ("Estrategia del QE inválida", "pruebas del QE"),
    ("Harness del QE", "pruebas del QE"),
    ("FIX-11", "pruebas del QE"),
    ("QE1=", "segunda opinión del QE en desacuerdo"),
    ("falta:", "especificación incompleta"),
    ("sin_fuente:", "especificación incompleta"),
    ("quote_not_found", "especificación incompleta"),
    ("la spec no es válida", "especificación incompleta"),
    ("no pasan la verificación", "entrega mal declarada"),
    ("Afirmaciones falsas", "entrega mal declarada"),
    ("el PO no acepta", "rechazo del PO"),
    ("CI en rojo", "CI"),
    ("sin evidencia", "herramienta sin medir"),
    ("intentos del Developer agotados", "código"),
    ("el QE pide escalar", "código"),
)
ARCHITECT_NOTE = " · El Arquitecto escala:"


def block_cause(reason: str) -> str:
    """Causa de un bloqueo, en palabras llanas, a partir de su motivo (la primera que encaja)."""
    own, _, note = reason.partition(ARCHITECT_NOTE.strip(" ·"))
    cause = next((cause for key, cause in BLOCK_CAUSES if key in own), "otra")
    if cause == "otra" and (
        "pruebas del QE" in note or "QE's" in note
    ):  # lo que dice el Arquitecto, si nada más
        return "pruebas del QE"
    return cause


def generation_analysis(registry: object, keys: list[str]) -> str:
    """Tabla en Markdown con coste, minutos, tokens por agente y bloqueos por causa de varias historias."""
    from collections import Counter

    minutes: Counter[str] = Counter()
    tokens: Counter[str] = Counter()
    blocks: Counter[str] = Counter()
    rows, cost = [], 0.0
    for key in keys:
        f = delivery_figures(registry, key)
        mins = cast_dict(f["minutos_por_agente"])
        minutes.update(mins)
        tokens.update(cast_dict(f["tokens_por_agente"]))
        blocks.update(cast_dict(f["bloqueos_por_causa"]))
        cost += float(f["coste_usd"])  # type: ignore[arg-type]
        rows.append(f"| {key} | {f['coste_usd']} | {round(sum(mins.values()))} |")
    total = sum(tokens.values()) or 1
    out = ["| Historia | Coste (USD) | Minutos de agentes |", "|---|---|---|", *rows,
           f"| **Total** | **{round(cost, 2)}** | **{round(sum(minutes.values()))}** |", "",
           "| Agente | Minutos | Tokens |", "|---|---|---|"]  # fmt: skip
    out += [f"| {r} | {round(m)} | {round(100 * tokens[r] / total)} % |" for r, m in minutes.most_common()]
    out += ["", "| Causa del bloqueo | Veces |", "|---|---|"]
    out += [f"| {c} | {n} |" for c, n in blocks.most_common()]
    return "\n".join(out)


def cast_dict(value: object) -> dict[str, float]:
    return value if isinstance(value, dict) else {}


BLOCK_EVENTS = ("build_escalated", "waiting_human")


def blocked_since(registry: object, key: str) -> float | None:
    """Segundos epoch del último bloqueo de la historia (para el vigilante de los 30 min)."""
    from datetime import datetime

    times = [e["at"] for e in registry.events(key) if e["kind"] in BLOCK_EVENTS]  # type: ignore[attr-defined]
    if not times:
        return None
    return datetime.fromisoformat(str(times[-1]).replace("Z", "+00:00")).timestamp()


def last_block_reason(registry: object, key: str) -> str:
    """Lo último que explica el bloqueo: el motivo del escalado o el último error de un agente."""
    for e in reversed(registry.events(key)):  # type: ignore[attr-defined]
        d = e["data"]
        if e["kind"] in ("escalated", "waiting_human") and (d.get("reason")):
            return str(d["reason"])[:500]
        if e["kind"] == "exception" and d.get("reasons"):
            return str(d["reasons"][0])[:500]
    return ""


def cmd_analisis(args: argparse.Namespace) -> int:
    from factory.control_plane.registry import Registry

    s = Settings.load()
    print(generation_analysis(Registry(s.db_path), args.items))
    return 0


def cmd_conversaciones(args: argparse.Namespace) -> int:
    from factory import cloud
    from factory.control_plane.convlog import ConversationLog

    s = Settings.load()
    if args.bajar:
        key = os.environ.get(cloud.KEY_ENV) or load_dotenv(config_file()).get(cloud.KEY_ENV, "")
        cloud.download_state(s.home, key, cloud.factory_repo())
    text = ConversationLog(s.home).read(args.item)
    if not text:
        print(f"No hay conversaciones de {args.item} (¿falta `factory conversaciones {args.item} --bajar`?)")
        return 1
    lines = text.splitlines()
    print("\n".join(lines[-args.lineas :] if args.lineas else lines))
    return 0


def cmd_dependencia(args: argparse.Namespace) -> int:
    """Graba el contrato real de una dependencia MCP (herramientas y llamadas con sus respuestas) en un
    fichero JSON para el producto (qa/dependencies/<nombre>.json)."""
    import json

    from factory.integrations.mcp_record import record

    calls = json.loads(Path(args.llamadas).read_text(encoding="utf-8")) if args.llamadas else []
    contract = record(args.url, calls, source=args.fuente or "", run=args.arranque or "")
    out = Path(args.salida)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(contract, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    errors = [c["tool"] for c in contract["calls"] if not c["response"] or "error" in c["response"]
              or (c["response"].get("result") or {}).get("isError")]  # fmt: skip
    print(f"{len(contract['tools'])} herramientas y {len(contract['calls'])} llamadas grabadas en {out}")
    for t in errors:
        print(f"MAL: la llamada a {t} devolvió un error")
    return 1 if errors else 0


def cmd_desbloquear(args: argparse.Namespace) -> int:
    """Quita el bloqueo de una historia: vuelve a «Por hacer» y la cola la retoma donde se quedó."""
    from factory.control_plane import board as tablero
    from factory.control_plane.queue import NEEDS_HUMAN

    _, jira, _ = _jira_for(args.product)
    jira.labels("po", args.item, remove=(NEEDS_HUMAN,))  # type: ignore[attr-defined]
    jira.go_to("po", args.item, tablero.TODO)  # type: ignore[attr-defined]
    field = jira.field_id(tablero.AGENT_FIELD)  # type: ignore[attr-defined]
    note = f"{tablero.now_madrid()} · {tablero.TODO} · desbloqueada por el orquestador"
    jira.set_agent("po", args.item, field, tablero.ORCHESTRATOR, note)  # type: ignore[attr-defined]
    print(f"{args.item}: desbloqueada")
    return 0


def progress_lines(
    issues: list[dict[str, Any]], agent_field: str | None, reasons: dict[str, str]
) -> list[str]:
    """Una línea por subtarea: completitud (100 % = desplegada) y bloqueo; y el total de cada historia."""
    from factory.control_plane import board as tablero

    lines: list[str] = []
    by_parent: dict[str, list[int]] = {}
    for issue in issues:
        f: dict[str, Any] = issue.get("fields") or {}
        status = tablero.status_name(issue)
        label = str(f.get(agent_field) or "") if agent_field else ""
        agent, pct = tablero.parse_label(label)
        if pct is None:  # sin dato aún: lo que vale su estado
            pct = tablero.STATE_PCT.get(status, 0)
        parent = (f.get("parent") or {}).get("key")
        if parent:
            by_parent.setdefault(str(parent), []).append(pct)
        else:
            continue
        line = f"{issue['key']}  {pct:>3} %  {status}" + (f" · {agent}" if agent else "")
        if status == tablero.BLOCKED:
            line += f"  ⛔ BLOQUEADA: {reasons.get(str(issue['key']), 'sin motivo')}"
        lines.append(line)
    for parent, values in by_parent.items():
        lines.append(f"{parent}  {sum(values) // len(values):>3} %  en total ({len(values)} subtareas)")
    return lines


def cmd_progreso(args: argparse.Namespace) -> int:
    """Completitud de cada subtarea y bloqueos, como los ve el orquestador."""
    from factory.control_plane import board as tablero
    from factory.integrations.jira import adf_text

    _, jira, _ = _jira_for(args.product)
    field = jira.field_id(tablero.AGENT_FIELD)  # type: ignore[attr-defined]
    fields = ",".join(x for x in ("status", "parent", field) if x)
    issues = jira.search("po", f"project = {jira.project} ORDER BY key", fields)  # type: ignore[attr-defined]
    reasons: dict[str, str] = {}
    for issue in issues:
        if tablero.status_name(issue) == tablero.BLOCKED:
            full = jira.full_issue("po", issue["key"])  # type: ignore[attr-defined]
            comments = full["fields"].get("comment", {}).get("comments", [])
            texts = [adf_text(c.get("body")) for c in comments]
            why = next((t for t in reversed(texts) if "BLOQUEADA" in t), texts[-1] if texts else "")
            reasons[issue["key"]] = tablero.blocked_line(why.replace("BLOQUEADA:", ""), 200)
    print("\n".join(progress_lines(issues, field, reasons)))
    return 0


def cmd_jira(args: argparse.Namespace) -> int:
    from factory.integrations import jira_setup

    _, jira, _ = _jira_for(args.product)
    print(jira_setup.dump(jira_setup.prepare(jira.setup_call, jira.project)))  # type: ignore[attr-defined]
    return 0


def cmd_pedir(args: argparse.Namespace) -> int:
    from factory import cloud
    from factory.control_plane.intake import IntakeError, submit

    _, jira, product = _jira_for(args.product)
    text = " ".join(args.texto)
    if text == "-":
        text = sys.stdin.read()
    try:
        key = submit(
            jira,  # type: ignore[arg-type]
            text=text,
            documents=[Path(a) for a in args.archivo],
            title=args.titulo,
            priority=args.prioridad,
        )
    except IntakeError as exc:
        raise SystemExit(str(exc)) from exc
    print(f"Petición {key} en la cola de {product}. El PO la troceará y la fábrica la construirá sola.")
    if not args.no_lanzar:
        started = subprocess.run(
            ["gh", "workflow", "run", "fabrica.yml", "--ref", "main", "--repo", cloud.factory_repo()],
            capture_output=True,
            check=False,
        )
        print("La fábrica en la nube se pone con ella ahora." if started.returncode == 0
              else "La fábrica en la nube la recogerá en su próxima vuelta (cada 15 minutos).")  # fmt: skip
    return 0


def _interrupt(signum: int, frame: object) -> None:
    raise KeyboardInterrupt


def cmd_cola(args: argparse.Namespace) -> int:
    import json
    import signal
    import time

    from factory.agents.runner import TimeBudgetReached, UsageLimitReached
    from factory.control_plane import board as tablero
    from factory.control_plane.board import AGENT_FIELD, Board
    from factory.control_plane.convlog import ConversationLog
    from factory.control_plane.queue import (
        BUILD_ESCALATED,
        WorkQueue,
        resume_at,
        resume_text,
        short_wait,
    )
    from factory.control_plane.registry import Registry
    from factory.control_plane.release import release_progress, run_with_release

    s, jira, product = _jira_for(args.product)
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    registry = Registry(s.db_path)
    convlog = ConversationLog(s.home)
    agent_field = jira.field_id(AGENT_FIELD)  # type: ignore[attr-defined]
    board = Board(
        transition=lambda k, st: jira.go_to("po", k, st),  # type: ignore[attr-defined]
        assign=lambda k, a, line: jira.set_agent("po", k, agent_field, a, line),  # type: ignore[attr-defined]
        log=lambda k, text: convlog.write(k, "tablero", text),
    )

    def recall(key: str) -> int | None:  # la completitud que ya figura en Jira (0.42.7)
        try:
            fields = jira.get_issue("po", key).get("fields") or {}  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - sin dato, se empieza por lo que valga el estado
            return None
        return tablero.parse_label(str(fields.get(agent_field) or ""))[1] if agent_field else None

    board.recall = recall

    def is_part(key: str) -> bool:
        from factory.control_plane.queue import PART_OF

        labels = (jira.get_issue("po", key).get("fields") or {}).get("labels") or []  # type: ignore[attr-defined]
        return any(str(label).startswith(PART_OF) for label in labels)

    def run_item(key: str, sources: dict[str, str]) -> tuple[str, str]:
        ns = argparse.Namespace(product=product, item=key, local=False, no_release=False, sources=None,
                                board=board, convlog=convlog, slot=queue.slots.get(key, 0))  # fmt: skip
        session = _Session(ns, need_sources=False)
        if is_part(key):  # REL-1 (0.52.0): una parte termina en pre; la historia completa sube a pro
            return session.run_slice(key, sources), session.last_reason
        return run_item_released(key, sources, session)

    def run_item_released(
        key: str, sources: dict[str, str], session: _Session | None = None
    ) -> tuple[str, str]:
        if session is None:
            ns = argparse.Namespace(product=product, item=key, local=False, no_release=False, sources=None,
                                    board=board, convlog=convlog)  # fmt: skip
            session = _Session(ns, need_sources=False)
        releaser = session.releaser()

        def release(item: str) -> ReleaseResult:
            # en dev: corren las pruebas completas del paso a producción (0.42.7)
            board.move(item, tablero.RELEASE, "Release (orquestador)", note="pruebas completas en marcha")
            return releaser.release(item)

        status, history = run_with_release(
            key, sources, run_slice=session.run_slice, release=release,
            progress=release_progress(registry, key), factory_fix=releaser.factory_fix,
        )  # fmt: skip
        for r in history:
            print(f"{key} release: {r.status} {r.rule_id or ''}".rstrip())
        reason = session.last_reason
        if history and history[-1].status != "released":  # se paró al pasar a producción
            last = history[-1]
            reason = "; ".join(x for x in (f"paso a producción: {last.detail}", *last.failures) if x)
        return status, reason

    def release_parent(key: str) -> tuple[str, str]:
        """REL-1 (0.52.0): todas las partes en pre → pruebas completas una vez y subida a pro."""
        from factory.integrations.jira import issue_sources

        if not any(e["kind"] == "merged" for e in registry.events(key)):  # sus partes ya están en dev
            registry.log_event(key, "merged", {"role": "orchestrator", "parts_in_dev": True}, "REL-1")
        sources = issue_sources(jira.full_issue("po", key), jira)  # type: ignore[attr-defined,arg-type]
        return run_item_released(key, sources)

    def event(item: str, kind: str, payload: dict[str, object]) -> None:
        registry.log_event(item, kind, payload, payload.get("rule_id"))  # type: ignore[arg-type]

    def escalated_version(key: str) -> str | None:
        last = registry.last_payload(key, BUILD_ESCALATED)
        return str(last["version"]) if last and last.get("version") else None

    def has_base() -> bool:  # la base común está en dev cuando dev trae el stack del producto
        # COPY-1 (0.99.0): se pregunta a GitHub. Antes se ponía al día la copia 0 (sync_clone: reset y
        # clean) y, con dos partes a la vez, se borraba el trabajo de la que estaba en esa copia (FACT-39).
        from factory.integrations.github import GitHubGateway
        from factory.products import ProductStore

        repo = ProductStore(s.home).get(product).github_repo
        return GitHubGateway(repo).has_file("qa/stack.json", ref="dev")

    def publish(key: str) -> str:
        from factory.integrations.github import GitHubGateway
        from factory.products import ProductStore

        repo = ProductStore(s.home).get(product).github_repo
        return GitHubGateway(repo).publish_pages(log=lambda text: convlog.write(key, "release", text))

    queue = WorkQueue(
        jira, _runner(s), run_item, event=event, worked=registry.worked_seconds,  # type: ignore[arg-type]
        version=_methodology_version(), escalated_version=escalated_version, has_base=has_base,
        board=board, convlog=convlog, publish=publish, metrics=lambda k: delivery_figures(registry, k),
        blocked_at=lambda k: blocked_since(registry, k), diagnose=lambda k: last_block_reason(registry, k),
        auto_unblocks=lambda k, v: sum(1 for e in registry.events(k)
                                       if e["kind"] == "auto_unblock" and e["data"].get("version") == v),
        release_parent=release_parent,
        parallel=int(os.environ.get("FACTORY_PARALLEL", "2")),  # PAR-1 (0.88.0): dos partes a la vez
    )  # fmt: skip
    # GitHub corta la vuelta con SIGTERM: se convierte en interrupción para apuntar el rato trabajado.
    signal.signal(signal.SIGTERM, _interrupt)
    pause_file = s.home / "pausa.json"
    paused_until = json.loads(pause_file.read_text())["hasta"] if pause_file.is_file() else 0.0
    if args.despertar:  # WAKE-1 (0.50.0): segundos hasta que haya algo que hacer (vacío: nada pendiente)
        wake = paused_until if time.time() < paused_until else queue.next_wake()
        wait = "" if wake is None else str(max(60, int(wake - time.time()) + 60))
        print(f"despertar en {wait} s" if wait else "nada pendiente")
        if args.github_output and (out := os.environ.get("GITHUB_OUTPUT")):
            with open(out, "a", encoding="utf-8") as fh:
                fh.write(f"espera={wait}\n")
        return 0
    if time.time() < paused_until:
        until = time.strftime("%d/%m %H:%M UTC", time.gmtime(paused_until))
        print(f"En pausa por el cupo de Claude hasta {until}")
        if args.hay_trabajo and args.github_output and (out := os.environ.get("GITHUB_OUTPUT")):
            with open(out, "a", encoding="utf-8") as fh:
                fh.write("trabajo=no\n")
        return 0
    pause_file.unlink(missing_ok=True)
    if args.hay_trabajo:
        busy = queue.needs_next_run(args.minutos * 60)
        print("hay trabajo" if busy else "cola vacía")
        if args.github_output and (out := os.environ.get("GITHUB_OUTPUT")):
            with open(out, "a", encoding="utf-8") as fh:
                fh.write(f"trabajo={'si' if busy else 'no'}\n")
        return 0
    started, waits = time.monotonic(), 0
    if os.environ.get("GITHUB_ACTIONS") and not os.environ.get(DEADLINE_ENV):
        os.environ[DEADLINE_ENV] = str(time.time() + HARD_STOP_MIN * 60)  # TIME-1
    while True:
        try:
            result = queue.tick()
        except TimeBudgetReached:
            pause_file.write_text(json.dumps({"hasta": time.time() + 60, "motivo": "fin de la vuelta"}))
            print("Se acaba el tiempo de esta vuelta: todo queda guardado y sigo en la siguiente.")
            return 0
        except UsageLimitReached as limit:
            until_ts = resume_at(limit, time.time())
            pause_file.write_text(json.dumps({"hasta": until_ts, "motivo": limit.detail}))
            print(f"Cupo de Claude agotado: todo queda como está. {resume_text(limit)}")
            return 0
        print(f"{result.action} {result.key or ''} {result.detail}".rstrip())
        if result.action == "idle" and not args.una and waits < 4:  # WAKE-2 (0.173.0); tope: nunca un bucle
            left = args.minutos * 60 - (time.monotonic() - started)
            if (pause := short_wait(queue.next_wake(), time.time(), left)) is not None:
                waits += 1
                print(f"Una parte bloqueada cumple su espera en {int(pause)} s: la vuelta la espera.")
                time.sleep(pause)
                continue
        if args.una or result.action in ("idle", "closed_parents"):
            return 0
        if (time.monotonic() - started) / 60 > args.minutos:
            print("Tiempo de esta vuelta agotado: sigo en la siguiente.")
            return 0


def cmd_nube(args: argparse.Namespace) -> int:
    from getpass import getpass

    from factory import cloud

    s = Settings.load()
    repo = cloud.factory_repo()
    key = os.environ.get(cloud.KEY_ENV) or load_dotenv(config_file()).get(cloud.KEY_ENV, "")
    if args.accion == "bajar":
        restored = cloud.download_state(s.home, key, repo)
        print(f"Estado recuperado: {', '.join(restored)}" if restored else "Aún no hay estado guardado")
        return 0
    if args.accion == "subir":
        cloud.upload_state(s.home, key, repo)
        print("Estado guardado (cifrado)")
        return 0
    # configurar: una sola vez desde tu equipo
    if not s.jira_ready():
        raise SystemExit("Primero configura Jira en .env")
    env_file = config_file()
    if not key:
        key = cloud.new_key()
        with env_file.open("a", encoding="utf-8") as fh:
            fh.write(f"\n# Clave del estado cifrado en la nube (NO la pierdas)\n{cloud.KEY_ENV}={key}\n")
        print(f"Clave nueva del estado guardada en .env ({cloud.KEY_ENV})")
    claude = getpass("Token de Claude (sale de `claude setup-token`; Intro para no cambiarlo): ").strip()
    gh_token = getpass("Token de GitHub de la fábrica (Intro para no cambiarlo): ").strip()
    secrets = {cloud.KEY_ENV: key, "JIRA_EMAIL": s.jira_email, "JIRA_API_TOKEN": s.jira_api_token}
    if claude:
        secrets["CLAUDE_CODE_OAUTH_TOKEN"] = claude
    if gh_token:
        secrets["FACTORY_GH_TOKEN"] = gh_token
    for name, value in secrets.items():
        cloud.set_secret(name, value, repo)
        print(f"  ✔ secreto {name}")
    for name, value in {"JIRA_SITE": s.jira_site, "FACTORY_GITHUB_OWNER": s.github_owner}.items():
        if value:
            cloud.set_variable(name, value, repo)
            print(f"  ✔ variable {name}")
    cloud.upload_state(s.home, key, repo)
    print("  ✔ estado actual de la fábrica subido (cifrado)")
    print("Listo: la fábrica en la nube trabaja sola cada 15 minutos.")
    return 0


def cmd_product(args: argparse.Namespace) -> int:
    from factory.products import Product, ProductStore, create_on_github, protect_branches, sync_clone

    s = Settings.load()
    store = ProductStore(s.home)
    if args.action == "list":
        for p in store.all():
            print(
                f"{p.name}\t{p.github_repo}\tJira: {p.jira_project or '-'}\t"
                f"stack: {', '.join(p.stacks) or '-'}"
            )
        return 0
    if not args.name:
        raise SystemExit("Indica el nombre del producto")
    if args.action == "add":
        github = args.github or (f"{s.github_owner}/{args.name}" if s.github_owner else None)
        if not github:
            raise SystemExit("Indica --github owner/repo o define GITHUB_OWNER en .env")
        product = store.add(Product(name=args.name, github_repo=github, jira_project=args.jira or None))
        if args.create:
            path = create_on_github(store, product, protect=protect_branches)
        else:
            path = sync_clone(store, product)
        print(f"Producto {product.name} → {product.github_repo} (copia gestionada en {path})")
        return 0
    if args.action == "set-jira":
        store.update(args.name, jira_project=args.jira)
        print(f"{args.name}: proyecto de Jira {args.jira}")
        return 0
    raise SystemExit(f"Acción desconocida: {args.action}")


def cmd_audit(args: argparse.Namespace) -> int:
    from factory.control_plane.identity import audit_table
    from factory.control_plane.registry import Registry

    s = Settings.load()
    print(audit_table(Registry(s.db_path).events(args.item)))
    return 0


def cmd_gates(args: argparse.Namespace) -> int:
    import json

    from factory.quality import standalone_evaluator
    from factory.quality.gates import export_plan, floor_plan
    from factory.quality.presets import missing_test_types, validate_stacks

    if args.action == "export":
        stacks = args.stack or []
        issues = validate_stacks(stacks) if stacks else []
        gaps = missing_test_types(stacks) if stacks else {}
        if issues or gaps:
            raise SystemExit(f"Stack no válido: {issues} {gaps}")
        print(json.dumps(export_plan(floor_plan(args.product, stacks)), ensure_ascii=False, indent=2))
        return 0
    return standalone_evaluator.main(args.rest)


def cmd_presets(args: argparse.Namespace) -> int:
    from factory.quality.presets import PHASES, phases_for

    for stage in ("dev", "main"):
        print(f"\n## Paso {'a pre (dev)' if stage == 'dev' else 'de pre a pro (main)'}")
        for phase, tools in phases_for(args.stack, stage).items():
            if not tools:
                continue
            print(f"- {phase} {PHASES[phase]}")
            for t in tools:
                flag = "" if t.blocking else " (solo informa)"
                print(f"    · {t.name}{flag}: {', '.join(t.metrics)}")
    return 0


def cmd_product_init(args: argparse.Namespace) -> int:
    from factory.product_template import write_skeleton

    target = Path(args.path).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    for f in write_skeleton(target, args.name or target.name):
        print(f"creado {f.relative_to(target)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="factory", description="Fábrica de software con agentes")
    # `run`, `release` y `cola` son internas (las usa la fábrica en la nube): no salen en la ayuda.
    public = "version,doctor,demo,pedir,nube,product,audit,gates,presets,product-init"
    sub = p.add_subparsers(dest="cmd", required=True, metavar=f"{{{public}}}")
    sub.add_parser("version", help="Versión de la herramienta y de la metodología").set_defaults(
        fn=cmd_version
    )
    sub.add_parser("doctor", help="Comprueba herramientas y configuración").set_defaults(fn=cmd_doctor)
    sub.add_parser("demo", help="Flujo completo con agentes simulados (sin IA)").set_defaults(fn=cmd_demo)
    r = sub.add_parser("run", description="Interna: ejecuta un item con agentes reales")
    r.add_argument("--product", required=True, help="Producto registrado (factory product list)")
    r.add_argument("--item", required=True, help="Clave del item (el ticket de Jira)")
    r.add_argument("--sources", help="Carpeta con las fuentes (texto). Sin ella, se lee el ticket de Jira")
    r.add_argument("--local", action="store_true", help="Mergea en la copia local, sin GitHub (pruebas)")
    r.add_argument("--no-release", action="store_true", help="Se queda en pre (dev): no sube a producción")
    r.set_defaults(fn=cmd_run)
    rl = sub.add_parser("release", description="Interna: pasa un item de pre (dev) a pro (main)")
    rl.add_argument("--product", required=True)
    rl.add_argument("--item", required=True)
    rl.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    rl.set_defaults(fn=cmd_release)
    pe = sub.add_parser("pedir", help="Pide algo a la fábrica: texto, documento o transcripción")
    pe.add_argument(
        "texto", nargs="*", help="Lo que quieres, en lenguaje natural ('-' para leerlo de la entrada)"
    )
    pe.add_argument("--archivo", action="append", default=[], help="Documento funcional o transcripción")
    pe.add_argument("--titulo", help="Título del ticket (si no, la primera línea)")
    pe.add_argument("--prioridad", choices=["Highest", "High", "Medium", "Low", "Lowest"])
    pe.add_argument("--product")
    pe.add_argument("--no-lanzar", action="store_true", help="No despertar ahora a la fábrica en la nube")
    pe.set_defaults(fn=cmd_pedir)
    co = sub.add_parser("cola", description="Interna: trabaja la cola de Jira (la usa la nube)")
    co.add_argument("--product")
    co.add_argument("--una", action="store_true", help="Solo una vuelta")
    co.add_argument("--hay-trabajo", action="store_true", help="Solo dice si hay algo que hacer")
    co.add_argument("--despertar", action="store_true", help="Solo dice en cuántos segundos volver a mirar")
    co.add_argument("--github-output", action="store_true", help=argparse.SUPPRESS)
    co.add_argument("--minutos", type=int, default=120, help="No empieza tickets nuevos pasado este tiempo")
    co.set_defaults(fn=cmd_cola)
    an = sub.add_parser("analisis", help="Coste, tiempo, tokens por agente y bloqueos de varias historias")
    an.add_argument("items", nargs="+", help="Claves de las historias, p. ej. FACT-16 FACT-17 …")
    an.set_defaults(fn=cmd_analisis)
    cv = sub.add_parser("conversaciones", help="Lo que se han dicho los agentes en una historia")
    cv.add_argument("item")
    cv.add_argument("--lineas", type=int, default=0, help="Solo las últimas N líneas")
    cv.add_argument("--bajar", action="store_true", help="Antes, baja el estado de la nube")
    cv.set_defaults(fn=cmd_conversaciones)
    de = sub.add_parser("desbloquear", help="Quita el bloqueo de una historia para que la cola la retome")
    de.add_argument("item")
    de.add_argument("--product")
    de.set_defaults(fn=cmd_desbloquear)
    dp = sub.add_parser("dependencia", help="Graba el contrato real de una dependencia MCP para el producto")
    dp.add_argument(
        "url", help="URL MCP (Streamable HTTP) del servicio real, p. ej. http://127.0.0.1:8000/mcp"
    )
    dp.add_argument("--llamadas", help="JSON con [{tool, arguments}] a grabar en orden, en una sesión")
    dp.add_argument("--fuente", help="De dónde sale el servicio (repositorio)")
    dp.add_argument("--arranque", help="Cómo se arranca el servicio real")
    dp.add_argument("--salida", required=True, help="Fichero de salida (qa/dependencies/<nombre>.json)")
    dp.set_defaults(fn=cmd_dependencia)
    pg = sub.add_parser("progreso", help="Completitud de cada subtarea (100 %% = desplegada) y bloqueos")
    pg.add_argument("--product")
    pg.set_defaults(fn=cmd_progreso)
    ji = sub.add_parser("jira", help="Prepara el tablero de Jira (estados, transiciones y campo Agente)")
    ji.add_argument("accion", choices=["preparar"])
    ji.add_argument("--product")
    ji.set_defaults(fn=cmd_jira)
    nu = sub.add_parser("nube", help="La fábrica en GitHub Actions: configurar, subir o bajar su estado")
    nu.add_argument("accion", choices=["configurar", "subir", "bajar"])
    nu.set_defaults(fn=cmd_nube)
    pd = sub.add_parser("product", help="Productos de la fábrica: alta, lista y Jira")
    pd.add_argument("action", choices=["add", "list", "set-jira"])
    pd.add_argument("name", nargs="?")
    pd.add_argument("--github", help="owner/repo (por defecto GITHUB_OWNER/<nombre>)")
    pd.add_argument("--jira", help="Clave del proyecto de Jira del producto")
    pd.add_argument(
        "--create", action="store_true", help="Crea el repositorio en GitHub (público y protegido)"
    )
    pd.set_defaults(fn=cmd_product)
    a = sub.add_parser("audit", help="Historial de un item: quién hizo qué y cuándo")
    a.add_argument("--item", required=True)
    a.set_defaults(fn=cmd_audit)
    g = sub.add_parser("gates", help="Plan de quality gates: exportar o evaluar")
    g.add_argument("action", choices=["export", "evaluate"])
    g.add_argument("--product", default="product")
    g.add_argument("--stack", action="append", help="Stack del producto (repetible)")
    g.add_argument("rest", nargs=argparse.REMAINDER, help="Argumentos del evaluador (tras --)")
    g.set_defaults(fn=cmd_gates)
    pr = sub.add_parser("presets", help="Muestra el preset de calidad de uno o varios stacks")
    pr.add_argument("--stack", action="append", required=True)
    pr.set_defaults(fn=cmd_presets)
    pi = sub.add_parser("product-init", help="Crea el esqueleto de un repositorio de producto")
    pi.add_argument("path")
    pi.add_argument("--name")
    pi.set_defaults(fn=cmd_product_init)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
