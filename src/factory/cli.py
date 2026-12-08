"""Línea de órdenes: `factory version | doctor | demo | product | run | release | audit | gates | presets`."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from importlib.metadata import version as pkg_version
from pathlib import Path
from typing import TYPE_CHECKING

from factory.settings import Settings

if TYPE_CHECKING:
    from factory.control_plane.release import Releaser, ReleaseResult


def _methodology_version() -> str:
    for base in (Path.cwd(), *Path(__file__).resolve().parents):
        f = base / "VERSION"
        if f.is_file():
            return f.read_text().strip()
    return "desconocida"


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


def _runner(s: Settings):  # type: ignore[no-untyped-def]
    from factory.agents.runner import ClaudeCodeRunner, DockerClaudeRunner

    if s.runner == "docker":
        return DockerClaudeRunner(s.agent_image)
    if s.runner == "local":
        return ClaudeCodeRunner(s.claude_bin)
    raise SystemExit("FACTORY_RUNNER=fake solo sirve para `factory demo` y los tests")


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
        self.repo = sync_clone(self.store, self.product)
        s.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry = Registry(s.db_path)
        self.github = GitHubGateway(self.product.github_repo)

    def notify(self, text: str) -> None:
        if self.jira is not None:
            self.jira.comment("po", self.args.item, text, item=self.args.item)  # type: ignore[attr-defined]

    def run_slice(self, item: str, sources: dict[str, str]) -> str:
        from factory.control_plane.publisher import GitHubPublisher, LocalPublisher, Publisher
        from factory.control_plane.workflow import Factory, SliceConfig
        from factory.products import sync_clone
        from factory.quality.container_harness import ContainerHarness
        from factory.workspace import GitWorkspace

        product = self.store.get(self.product.name)  # el stack puede haberse fijado en el item anterior
        sync_clone(self.store, product)
        harness = ContainerHarness(qe_image=self.settings.qe_image)
        ws = GitWorkspace(self.repo, self.store.hidden_dir(product.name, item), sources, harness=harness)
        publisher: Publisher = LocalPublisher(ws) if self.args.local else GitHubPublisher(ws, self.github)

        def on_stack(stacks: list[str], paths: list[str]) -> None:
            self.store.update(product.name, stacks=stacks, allowed_paths=paths)

        config = SliceConfig(
            item=item,
            product=product.name,
            allowed_paths=tuple(product.allowed_paths),
            needs_stack=not product.has_stack,
        )
        final = Factory(
            _runner(self.settings), self.registry, ws, config,
            publisher=publisher, on_stack=on_stack, notify=self.notify,
        ).run()  # fmt: skip
        if final["status"] == "escalated":
            print(f"{item}: escalado — {final.get('escalation_reason')}")
        return str(final["status"])

    def releaser(self) -> Releaser:
        from factory.control_plane.release import Releaser

        def git(*a: str) -> str:
            return subprocess.run(
                ["git", "-C", str(self.repo), *a], capture_output=True, text=True, check=True
            ).stdout.strip()

        return Releaser(
            self.registry, self.github, _runner(self.settings), self.product.name, git, notify=self.notify
        )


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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="factory", description="Fábrica de software con agentes")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version", help="Versión de la herramienta y de la metodología").set_defaults(
        fn=cmd_version
    )
    sub.add_parser("doctor", help="Comprueba herramientas y configuración").set_defaults(fn=cmd_doctor)
    sub.add_parser("demo", help="Flujo completo con agentes simulados (sin IA)").set_defaults(fn=cmd_demo)
    r = sub.add_parser("run", help="Ejecuta un item de un producto con agentes reales")
    r.add_argument("--product", required=True, help="Producto registrado (factory product list)")
    r.add_argument("--item", required=True, help="Clave del item (el ticket de Jira)")
    r.add_argument("--sources", help="Carpeta con las fuentes (texto). Sin ella, se lee el ticket de Jira")
    r.add_argument("--local", action="store_true", help="Mergea en la copia local, sin GitHub (pruebas)")
    r.add_argument("--no-release", action="store_true", help="Se queda en pre (dev): no sube a producción")
    r.set_defaults(fn=cmd_run)
    rl = sub.add_parser("release", help="Pasa un item de pre (dev) a pro (main)")
    rl.add_argument("--product", required=True)
    rl.add_argument("--item", required=True)
    rl.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    rl.set_defaults(fn=cmd_release)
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
    args = p.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
