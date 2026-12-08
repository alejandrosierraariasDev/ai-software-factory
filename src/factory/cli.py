"""Línea de órdenes: `factory version | doctor | demo | product | run | audit | gates | presets`."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from importlib.metadata import version as pkg_version
from pathlib import Path

from factory.settings import Settings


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


def cmd_run(args: argparse.Namespace) -> int:
    from factory.control_plane.identity import audit_table
    from factory.control_plane.publisher import GitHubPublisher, LocalPublisher, Publisher
    from factory.control_plane.registry import Registry
    from factory.control_plane.workflow import Factory, SliceConfig
    from factory.integrations.github import GitHubGateway
    from factory.products import ProductStore, sync_clone
    from factory.workspace import GitWorkspace

    s = Settings.load()
    store = ProductStore(s.home)
    product = store.get(args.product)
    sources, jira = _sources(args, s, product.jira_project)
    if not sources or not any(v.strip() for v in sources.values()):
        raise SystemExit("Las fuentes están vacías: no hay nada que construir")
    repo = sync_clone(store, product)
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    registry = Registry(s.db_path)
    ws = GitWorkspace(repo, store.hidden_dir(product.name, args.item), sources)
    publisher: Publisher = (
        LocalPublisher(ws) if args.local else GitHubPublisher(ws, GitHubGateway(product.github_repo))
    )

    def on_stack(stacks: list[str], paths: list[str]) -> None:
        store.update(product.name, stacks=stacks, allowed_paths=paths)

    def notify(text: str) -> None:
        if jira is not None:
            jira.comment("po", args.item, text, item=args.item)  # type: ignore[attr-defined]

    config = SliceConfig(
        item=args.item,
        product=product.name,
        allowed_paths=tuple(product.allowed_paths),
        needs_stack=not product.has_stack,
    )
    final = Factory(
        _runner(s), registry, ws, config, publisher=publisher, on_stack=on_stack, notify=notify
    ).run()
    print(audit_table(registry.events(args.item)))
    print(
        f"\nResultado: {final['status']}"
        + (f" — {final.get('escalation_reason')}" if final["status"] == "escalated" else "")
    )
    return 0 if final["status"] == "merged" else 2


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
    r.set_defaults(fn=cmd_run)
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
