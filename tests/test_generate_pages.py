"""PUB-1 (0.54.0): la web publicada se genera con la app viva y sus dependencias reales."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "factory"
    / "templates"
    / "product"
    / "qa"
    / "generate-pages.py"
)

APP = """
import http.server, os, urllib.request
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/estilo.css":
            body = b"body{}"
        else:
            dep = urllib.request.urlopen(os.environ["DEP_URL"]).status
            body = (f'<html><link href="/estilo.css"><h1>T</h1><p>{BODY} {dep}</p></html>').encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _product(tmp: Path, body: str) -> tuple[Path, Path]:
    repo, out = tmp / "repo", tmp / "repo" / "dist"
    (repo / "qa" / "dependencies").mkdir(parents=True)
    out.mkdir()
    (out / "index.html").write_text("<html><h1>T</h1></html>")
    dep_port, app_port = _free_port(), _free_port()
    (repo / "app.py").write_text(APP.replace("{BODY}", body))
    (repo / "qa" / "dependencies.json").write_text(json.dumps({"dep": "DEP_URL"}))
    run = {"command": f"{sys.executable} -m http.server {dep_port} --bind 127.0.0.1", "port": dep_port}
    (repo / "qa" / "dependencies" / "dep.json").write_text(json.dumps({"run": run}))
    publish = {"serve": f"{sys.executable} app.py", "port": app_port, "health": "/estilo.css",
               "must_contain": ["datos"]}  # fmt: skip
    (repo / "qa" / "publish.json").write_text(json.dumps(publish))
    return repo, out


def _generate(repo: Path, out: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), str(out)], cwd=repo, capture_output=True, text=True,
                          timeout=120, check=False)  # fmt: skip


def test_the_published_page_is_generated_from_the_live_app(tmp_path: Path) -> None:
    repo, out = _product(tmp_path, "datos del INE")
    res = _generate(repo, out)
    assert res.returncode == 0, res.stdout + res.stderr
    html = (out / "index.html").read_text()
    assert "datos del INE 200" in html  # la app habló con la dependencia real
    assert 'href="./estilo.css"' in html and (out / "estilo.css").read_text() == "body{}"


def test_a_page_without_what_was_asked_is_not_published(tmp_path: Path) -> None:
    repo, out = _product(tmp_path, "nada")
    res = _generate(repo, out)
    assert res.returncode != 0 and "no contiene «datos»" in res.stdout + res.stderr


def test_without_live_dependencies_the_static_web_is_kept(tmp_path: Path) -> None:
    out = tmp_path / "dist"
    out.mkdir()
    (out / "index.html").write_text("<html>estática</html>")
    res = _generate(tmp_path, out)
    assert res.returncode == 0 and (out / "index.html").read_text() == "<html>estática</html>"
