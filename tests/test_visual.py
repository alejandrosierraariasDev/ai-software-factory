"""VISUAL-1 (0.85.0): la fábrica mira la página en móvil y escritorio, con capturas para el PO."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from factory.quality import visual
from factory.quality.container_harness import ContainerHarness
from tests.test_release_harness import JUNIT, _hidden, _product, strategy

# Lo que midió la comprobación en la web real de FACT-16 (16-12, a 375 px)
FACT_16 = {
    "375": {
        "overflow": 0,
        "repeated": ["Fuente: Instituto Nacional de Estadística (INE). Operaciones estadísticas del INE"],
        "overlaps": ["«2018» / «2019»", "«2019» / «2020»"],
    },
    "1280": {"overflow": -15, "repeated": [], "overlaps": []},
}


def test_each_kind_of_visual_problem_is_reported_in_plain_words() -> None:
    found = visual.problems(FACT_16 | {"768": {"overflow": 40}})
    assert any("aparece repetido" in p and p.startswith("a 375 px") for p in found)
    assert any("se pisan o se pegan: «2018» / «2019»" in p for p in found)
    assert any("se sale 40 px" in p for p in found)
    assert not any(p.startswith("a 1280 px") for p in found)  # en escritorio estaba bien


def test_the_check_looks_for_overflow_repeated_and_overlapping_text() -> None:
    compile(visual.TEST_SOURCE, visual.TEST_FILE, "exec")
    for what in ("scrollWidth", "repeated", "overlaps", "svg text"):
        assert what in visual.CHECK_JS
    assert "test_tc_" not in visual.TEST_SOURCE  # no se confunde con una prueba del QE


def test_the_harness_adds_the_check_and_keeps_the_screenshots(tmp_path: Path) -> None:
    hidden = _hidden(tmp_path, "blackbox")
    suites: list[set[str]] = []

    def docker(cmd: Sequence[str], cwd: Path | None, timeout: int) -> int:
        if "run" in cmd and any(a.endswith(":/out") for a in cmd):
            qe = Path(next(a for a in cmd if a.endswith(":/qe:ro")).removesuffix(":/qe:ro"))
            suites.append({p.name for p in qe.iterdir()})
            out = Path(next(a.split(":")[0] for a in cmd if a.endswith(":/out")))
            (out / "blackbox.xml").write_text(JUNIT.format(a="test_tc_calc_1_a", b="test_tc_calc_2_b"))
            (out / "visual.json").write_text(json.dumps(FACT_16))
            (out / "visual-375.png").write_bytes(b"png")
        return 0

    ContainerHarness(exec=docker).run(_product(tmp_path), hidden, strategy())
    assert suites and visual.TEST_FILE in suites[0]
    assert not (hidden / "blackbox" / visual.TEST_FILE).exists()  # la suite del QE no se toca
    looks, shots = visual.read(hidden / "visual")
    assert shots == ["visual-375.png"] and any("repetido" in p for p in looks)


def test_pytest_really_collects_the_check(tmp_path: Path) -> None:
    """0.89.0 (VISUAL-2): se llamaba zz_factory_visual.py y pytest no la recogía: en la nube no se ejecutó
    nunca y la prueba anterior solo miraba que el fichero estuviera. Ahora la recoge el pytest de verdad."""
    import subprocess
    import sys

    (tmp_path / visual.TEST_FILE).write_text(visual.TEST_SOURCE)
    cmd = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"]
    out = subprocess.run([*cmd, "--rootdir", str(tmp_path), str(tmp_path)], capture_output=True, text=True)
    assert "test_factory_visual" in out.stdout, out.stdout + out.stderr


def test_a_check_that_left_no_result_is_reported(tmp_path: Path) -> None:
    (tmp_path / "out").mkdir()
    visual.collect(tmp_path / "out", tmp_path / "visual")
    assert visual.missing(tmp_path / "visual") and visual.read(tmp_path / "visual") == ([], [])
    (tmp_path / "out" / "visual.json").write_text("{}")  # sin página: hay resultado, vacío
    visual.collect(tmp_path / "out", tmp_path / "visual")
    assert not visual.missing(tmp_path / "visual")


SR_ONLY_PAGE = """<html><body style="font:16px sans-serif">
<p>Fuente: Operaciones estadísticas del INE, serie completa</p>
<ul style="position:absolute;top:0;left:0;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)">
<li>2018</li><li>100.0</li></ul>
<ul style="position:absolute;top:0;left:0;clip:rect(0 0 0 0)"><li>2019</li></ul>
<div style="position:relative"><span>Visible A</span>
<span style="position:absolute;left:0;top:0">Visible B</span></div>
</body></html>"""


def test_text_hidden_for_screen_readers_does_not_count_as_overlapping() -> None:
    """SRONLY-1 (0.109.0): en FACT-54 la lista de datos del gráfico para lectores de pantalla (oculta con
    clip-path: inset(50%)) contaba como texto que pisaba «Fuente:». El Developer agotó dos veces sus 30 min
    y el Arquitecto le pidió quitarla de la accesibilidad (display:none). Lo oculto solo a la vista no se
    mide; lo que de verdad se pisa, sí."""
    for pattern in ("clipPath", "s.clip ", "r.width <= 1 && r.height <= 1", "!srOnly(e)"):
        assert pattern in visual.CHECK_JS, pattern
    sync_api = pytest.importorskip("playwright.sync_api")  # con navegador, se comprueba de verdad
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.set_content(SR_ONLY_PAGE)
        found = page.evaluate(visual.CHECK_JS)
        browser.close()
    assert found["overlaps"] == ["«Visible A» / «Visible B»"]


def test_the_qe_gets_the_real_map_of_the_app_when_fixing_its_tests(tmp_path: Path) -> None:
    """MAP-1 (0.116.0): en FACT-55 las pruebas del QE abrían la portada y el gráfico estaba en «Relaciones»;
    en FACT-56 buscaban el contrato en otra página. El QE no ve la app. La comprobación de la fábrica recorre
    las páginas de la app y, al corregir, el QE recibe ese mapa (página, título, encabezados, marcas)."""
    import json as _json

    assert "def page_map(browser, url)" in visual.TEST_SOURCE and visual.PAGES in visual.TEST_SOURCE
    compile(visual.TEST_SOURCE, visual.TEST_FILE, "exec")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "visual.json").write_text("{}")
    pages = [
        {"page": "/", "title": "INE", "headings": ["Portada"], "testids": ["enlace-relaciones"]},
        {"page": "/relaciones.html", "title": "Relaciones", "headings": ["IPC"], "testids": ["grafico-ipc"]},
    ]
    (tmp_path / "out" / visual.PAGES).write_text(_json.dumps(pages))
    visual.collect(tmp_path / "out", tmp_path / "visual")
    text = visual.page_map(tmp_path / "visual")
    assert "/relaciones.html: «Relaciones»" in text and "grafico-ipc" in text
    assert visual.page_map(tmp_path / "nada") == ""

    sync_api = pytest.importorskip("playwright.sync_api")  # con navegador, se recorre de verdad
    import http.server
    import threading

    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text(
        '<title>INE</title><h1>Portada</h1><a href="relaciones.html" data-testid="ir">Relaciones</a>'
        '<a href="https://www.ine.es/">fuera</a>'
    )
    (site / "relaciones.html").write_text(
        '<title>Relaciones</title><h2>IPC</h2><div data-testid="grafico-ipc">'
    )
    handler = lambda *a: http.server.SimpleHTTPRequestHandler(*a, directory=str(site))  # noqa: E731
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    scope: dict[str, object] = {}
    exec(compile(visual.TEST_SOURCE, visual.TEST_FILE, "exec"), scope)
    try:
        with sync_api.sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception:  # noqa: BLE001
                pytest.skip("sin Chromium instalado")
            found = scope["page_map"](browser, f"http://127.0.0.1:{server.server_port}/")  # type: ignore[operator]
            browser.close()
    finally:
        server.shutdown()
    assert [p["page"] for p in found] == ["/", "/relaciones.html"]
    assert found[1]["testids"] == ["grafico-ipc"] and found[1]["headings"] == ["IPC"]


def test_the_map_lists_each_page_once() -> None:
    """MAP-1: «/» e «/index.html» (o la portada con y sin barra) salían como dos páginas."""
    assert (
        'removesuffix("index.html")' in visual.TEST_SOURCE
        and 'x["page"] for x in pages' in visual.TEST_SOURCE
    )


def test_the_po_also_sees_the_pages_that_are_not_the_home(tmp_path: Path) -> None:
    """SHOTS-1 (0.172.0): en FACT-79 la pirámide estaba en `/relaciones.html` y al PO solo se le enseñaba la
    captura de la portada: con las pruebas en verde rechazó siete criterios porque «no aparece ninguna
    pirámide». Se capturan también las páginas que tienen algo que la portada no tiene (como mucho 3)."""
    scope: dict[str, Any] = {}
    exec(compile(visual.TEST_SOURCE, visual.TEST_FILE, "exec"), scope)
    pages = [
        {"page": "/", "testids": ["marca", "grafico"]},
        {"page": "/copia.html", "testids": ["marca"]},  # nada que la portada no tenga: no se captura
        {"page": "/relaciones.html", "testids": ["marca", "piramide"]},
        *({"page": f"/p{i}.html", "testids": [f"x{i}"]} for i in range(5)),
    ]
    assert scope["other_pages"](pages) == ["/relaciones.html", "/p0.html", "/p1.html"]
    assert scope["other_pages"]([]) == []
    assert scope["shot_name"]("/relaciones.html") == "visual-1280-relaciones-html.png"

    out, dest = tmp_path / "out", tmp_path / "visual"
    out.mkdir()
    (out / "visual.json").write_text("{}")
    for name in ("visual-375.png", "visual-1280.png", "visual-1280-relaciones-html.png"):
        (out / name).write_bytes(b"png")
    visual.collect(out, dest)
    assert visual.read(dest)[1] == ["visual-1280-relaciones-html.png", "visual-1280.png", "visual-375.png"]
