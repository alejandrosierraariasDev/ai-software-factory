"""Fichero de la FÁBRICA (PUB-1, 0.54.0): genera la web publicada a partir de la app viva.

GitHub Pages solo sirve ficheros fijos. Si la app monta sus páginas en el servidor consultando dependencias
vivas (p. ej. el MCP del INE), publicar solo el esqueleto deja una web vacía. Este script:

1. arranca cada dependencia real con la receta `run` de su contrato (qa/dependencies/<nombre>.json);
2. arranca la app (publish.json `serve`; por defecto `npm start` si package.json lo tiene) apuntando a ellas;
3. descarga las páginas (publish.json `pages`, por defecto ["/"]) y sus recursos locales al directorio de
   publicación, con rutas relativas (Pages sirve el producto bajo /<repo>/);
4. comprueba que la página generada no es el esqueleto ni contiene menos que lo pedido (`must_contain`).

Sin dependencias con receta `run`, no hace nada: la web estática de publish.json se publica tal cual.
Uso: python3 qa/generate-pages.py <directorio de publicación>
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

APP_PORT = 8080
WAIT_DEP_S = 300
WAIT_APP_S = 180
SKIP = ("//", "#", "data:", "mailto:")


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _get(url: str, timeout: float = 120) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "factory-pages"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - la app local
        return bytes(r.read())


def _wait_port(port: int, timeout: float, what: str) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket() as s:
            s.settimeout(2)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(2)
    sys.exit(f"::error::{what} no abrió el puerto {port} en {timeout:.0f} s")


def _wait_http(base: str, paths: list[str], timeout: float) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        for path in paths:
            try:
                _get(base + path, 60)
                return
            except Exception:  # noqa: BLE001 - aún arrancando (o esa ruta no existe)
                pass
        time.sleep(2)
    sys.exit(f"::error::la app no respondió en {base} en {timeout:.0f} s")


def _text(html: str) -> str:
    html = re.sub(r"<(script|style)\b.*?</\1>", " ", html, flags=re.S | re.I)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _localize(html: str, base: str, page: str, assets: set[str]) -> str:
    """Rutas de la app → relativas a la página (Pages sirve bajo /<repo>/); apunta los recursos a bajar."""
    depth = len([p for p in page.strip("/").split("/") if p])
    prefix = "../" * depth or "./"

    def local(m: re.Match[str]) -> str:
        attr, url = m.group(1), m.group(2)
        if urlparse(url).scheme or url.startswith(SKIP):
            return m.group(0)
        path = urlparse(urljoin(base + page, url)).path
        assets.add(path)
        return f'{attr}="{prefix}{path.lstrip("/")}"'

    return re.sub(r'\b(href|src)="([^"]+)"', local, html)


def _start_dependencies(
    repo: Path, deps: dict[str, str], env: dict[str, str], procs: list[subprocess.Popen[bytes]]
) -> bool:
    started = False
    for name, var in deps.items():
        run = _load(repo / "qa" / "dependencies" / f"{name}.json").get("run")
        if not isinstance(run, dict):
            continue
        port = int(run.get("port", 8000))
        print(f"Arranco la dependencia real {name}: {run['command']}")
        dep_env = {**os.environ, **{k: str(v) for k, v in run.get("env", {}).items()}}
        procs.append(subprocess.Popen(run["command"], shell=True, env=dep_env,  # noqa: S602 - del contrato
                                      start_new_session=True))  # fmt: skip
        _wait_port(port, WAIT_DEP_S, name)
        env[var] = f"http://127.0.0.1:{port}{run.get('path', '')}"
        started = True
    return started


def main(out_dir: str) -> int:
    repo, out = Path.cwd(), Path(out_dir)
    deps = _load(repo / "qa" / "dependencies.json")
    publish = _load(repo / "qa" / "publish.json")
    env = dict(os.environ)
    procs: list[subprocess.Popen[bytes]] = []
    try:
        if not _start_dependencies(repo, deps, env, procs):
            print("Sin dependencias vivas con receta de arranque: se publica la web estática tal cual.")
            return 0
        pkg = repo / "package.json"
        npm_start = pkg.is_file() and '"start"' in pkg.read_text(encoding="utf-8")
        serve = publish.get("serve") or ("npm start" if npm_start else "")
        if not serve:
            sys.exit("::error::publish.json no dice cómo arrancar la app (`serve`) para generar la web")
        port = int(publish.get("port", APP_PORT))
        env.setdefault("PORT", str(port))
        print(f"Arranco la app: {serve}")
        procs.append(subprocess.Popen(serve, shell=True, env=env, start_new_session=True))  # noqa: S602
        base = f"http://127.0.0.1:{port}"
        _wait_http(base, [publish["health"]] if publish.get("health") else ["/health", "/"], WAIT_APP_S)
        shell = out / "index.html"
        shell_text = _text(shell.read_text(encoding="utf-8")) if shell.is_file() else ""
        assets: set[str] = set()
        for page in publish.get("pages") or ["/"]:
            html = _localize(_get(base + page).decode("utf-8"), base, page, assets)
            name = page.strip("/")
            target = out / name / "index.html" if name else out / "index.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(html, encoding="utf-8")
            text = _text(html)
            print(f"Generada {page}: {len(text)} caracteres de texto")
            if not name and shell_text and text == shell_text:
                sys.exit("::error::la página generada es igual al esqueleto estático: la app no montó nada")
            for needed in publish.get("must_contain", []):
                if needed not in text:
                    sys.exit(f"::error::la página {page} generada no contiene «{needed}»")
        for path in sorted(assets):
            if "." not in path.rsplit("/", 1)[-1]:
                continue  # otra página, no un recurso
            dest = out / path.lstrip("/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                dest.write_bytes(_get(base + path))
            except Exception as exc:  # noqa: BLE001
                print(f"::warning::no se pudo descargar {path}: {exc}")
        return 0
    finally:  # cada proceso con sus hijos (npm → node, uvx → python): si no, dejan la salida abierta
        for p in procs:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGTERM)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "dist"))
