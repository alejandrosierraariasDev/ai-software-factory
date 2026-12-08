"""Línea de órdenes de la fábrica: `factory version | doctor | demo | run | audit`."""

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
    _check(
        "repositorio del producto",
        s.product_repo is not None and s.product_repo.is_dir(),
        str(s.product_repo or "FACTORY_PRODUCT_REPO sin definir"),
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


def cmd_run(args: argparse.Namespace) -> int:
    from factory.control_plane.identity import audit_table
    from factory.control_plane.registry import Registry
    from factory.control_plane.workflow import Factory, SliceConfig
    from factory.workspace import GitWorkspace

    s = Settings.load()
    if s.product_repo is None:
        raise SystemExit("Define FACTORY_PRODUCT_REPO en .env")
    sources = {
        f"file://{p.name}": p.read_text(encoding="utf-8")
        for p in sorted(Path(args.sources).iterdir())
        if p.is_file()
    }
    if not sources:
        raise SystemExit("No hay fuentes en el directorio indicado")
    s.db_path.parent.mkdir(parents=True, exist_ok=True)
    registry = Registry(s.db_path)
    ws = GitWorkspace(s.product_repo, s.hidden_tests_dir / args.item, sources)
    allowed = tuple(args.allow) if args.allow else ("src/*", "tests/*")
    final = Factory(_runner(s), registry, ws, SliceConfig(item=args.item, allowed_paths=allowed)).run()
    print(audit_table(registry.events(args.item)))
    print(
        f"\nResultado: {final['status']}"
        + (f" — {final.get('escalation_reason')}" if final["status"] == "escalated" else "")
    )
    return 0 if final["status"] == "merged" else 2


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
    r = sub.add_parser("run", help="Ejecuta una rebanada con agentes reales")
    r.add_argument("--item", required=True, help="Clave del item (p. ej. el ticket de Jira)")
    r.add_argument("--sources", required=True, help="Directorio con las fuentes autorizadas (texto)")
    r.add_argument("--allow", action="append", help="Ficheros que puede escribir el Developer (repetible)")
    r.set_defaults(fn=cmd_run)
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
