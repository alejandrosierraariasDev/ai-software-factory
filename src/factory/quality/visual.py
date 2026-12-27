"""VISUAL-1 (0.85.0): la fábrica mira la página como la vería una persona, en móvil y en escritorio.

En FACT-16 la web pasó todas las pruebas, pero la línea de la fuente salía dos veces y los años del eje del
gráfico se pisaban en el móvil: ni el QE ni el PO veían la página. Mientras la app está arrancada para las
pruebas de caja negra, la fábrica añade esta prueba suya (no del QE): hace capturas a 375 y 1280 px y
comprueba que nada se sale de la pantalla, que no hay textos largos repetidos y que no hay textos que se
pisen o se peguen. El resultado va a `/out/visual.json` y las capturas a `/out/visual-<ancho>.png`.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

WIDTHS = (375, 1280)
TEST_FILE = "test_zz_factory_visual.py"  # pytest solo recoge test_*.py; sin ID de caso: no es del QE
MISSING = "missing.txt"
MAX_VISUAL_REJECTIONS = (
    1  # COST-1 (0.95.0): era 2  # lo visual nunca bloquea una historia: tras 2 vueltas, solo se avisa
)

CHECK_JS = Path(__file__).with_name("visual_check.js").read_text(encoding="utf-8")
PAGES = "pages.json"  # MAP-1 (0.116.0): mapa real de la app
MAX_PAGES = 12
MAX_OTHER = 3  # SHOTS-1 (0.172.0): páginas, además de la portada, que se le enseñan al PO
# MAP-1: título, encabezados, marcas data-testid y enlaces de cada página que sirve la app
MAP_JS = """() => ({
  title: document.title,
  headings: [...document.querySelectorAll('h1,h2')].map(h => h.innerText.trim()).filter(Boolean).slice(0, 8),
  testids: [...new Set([...document.querySelectorAll('[data-testid]')]
    .map(e => e.dataset.testid))].slice(0, 60),
  links: [...document.querySelectorAll('a[href]')].map(a => a.href)
})"""

TEST_SOURCE = f'''"""Comprobación visual de la fábrica (VISUAL-1). No la escribe el QE."""
import json
import os
import re
from pathlib import Path
from urllib.parse import urljoin

CHECK_JS = {CHECK_JS!r}
MAP_JS = {MAP_JS!r}


def page_map(browser, url):
    """MAP-1: recorre las páginas de la app desde la portada (mismo origen) para dar al QE el mapa real."""
    from urllib.parse import urlparse

    origin, seen, queue, pages = urlparse(url).netloc, set(), [url], []
    while queue and len(pages) < {MAX_PAGES}:
        u = queue.pop(0)
        u = u if "#/" in u else u.split("#")[0]
        if u in seen:
            continue
        seen.add(u)
        page = browser.new_page()
        try:
            resp = page.goto(u, wait_until="networkidle", timeout=30000)
            if resp is None or "html" not in (resp.headers.get("content-type") or ""):
                continue
            info = page.evaluate(MAP_JS)
        except Exception:
            continue
        finally:
            page.close()
        p = urlparse(u)
        key = (p.path or "/").removesuffix("index.html") + ("#" + p.fragment if p.fragment else "")
        if key not in {{x["page"] for x in pages}}:  # «/» e «/index.html» son la misma página
            pages.append({{"page": key, **{{k: v for k, v in info.items() if k != "links"}}}})
        queue += [l for l in info.get("links") or [] if urlparse(l).netloc == origin]
    return pages


def other_pages(pages):
    """SHOTS-1: páginas, además de la primera, con algo que la primera no tiene (por sus marcas)."""
    home = set(pages[0].get("testids") or []) if pages else set()
    return [p["page"] for p in pages[1:] if set(p.get("testids") or []) - home][:{MAX_OTHER}]


def shot_name(page):
    return "visual-1280-" + re.sub(r"[^a-zA-Z0-9]+", "-", page).strip("-") + ".png"


def test_factory_visual(browser):
    out, url, found = Path("/out"), os.environ["APP_URL"], {{}}
    for width in {WIDTHS!r}:
        page = browser.new_page(viewport={{"width": width, "height": 900}})
        try:
            resp = page.goto(url, wait_until="networkidle", timeout=60000)
            if resp is None or "html" not in (resp.headers.get("content-type") or ""):
                (out / "visual.json").write_text("{{}}")  # la app no sirve una página: nada que mirar
                return
            page.screenshot(path=str(out / f"visual-{{width}}.png"), full_page=True)
            found[str(width)] = page.evaluate(CHECK_JS)
        finally:
            page.close()
    (out / "visual.json").write_text(json.dumps(found, ensure_ascii=False))
    try:
        pages = page_map(browser, url)
        (out / "{PAGES}").write_text(json.dumps(pages, ensure_ascii=False))
        for key in other_pages(pages):  # SHOTS-1: el PO ve también las páginas que no son la portada
            page = browser.new_page(viewport={{"width": 1280, "height": 900}})
            try:
                page.goto(urljoin(url, key), wait_until="networkidle", timeout=30000)
                page.screenshot(path=str(out / shot_name(key)), full_page=True)
            finally:
                page.close()
    except Exception:
        pass  # el mapa y las otras páginas ayudan; nunca hacen fallar la comprobación
'''


def problems(found: dict[str, Any]) -> list[str]:
    """Problemas en palabras llanas a partir de lo que midió la prueba en cada ancho."""
    out: list[str] = []
    for width, r in sorted(found.items(), key=lambda x: int(x[0])):
        if int(r.get("overflow") or 0) > 1:
            out.append(f"a {width} px la página se sale {r['overflow']} px por la derecha (scroll lateral)")
        for text in r.get("repeated") or []:
            out.append(f"a {width} px el texto «{text}» aparece repetido")
        if clashes := list(r.get("overlaps") or []):
            out.append(f"a {width} px hay textos que se pisan o se pegan: " + ", ".join(clashes[:4]))
    return list(dict.fromkeys(out))


def collect(out: Path, dest: Path) -> None:
    """Guarda en `dest` el resultado y las capturas de la última comprobación (o lo borra si no hubo)."""
    if dest.exists():
        shutil.rmtree(dest)
    files = [out / "visual.json", out / PAGES, *sorted(out.glob("visual-*.png"))]  # SHOTS-1: y otras páginas
    dest.mkdir(parents=True)
    if not (out / "visual.json").is_file():
        # VISUAL-2 (0.89.0): en la nube no se ejecutó y nadie lo notó. Si no hay resultado, se dice.
        (dest / MISSING).write_text("la comprobación visual no dejó resultado")
        return
    for f in files:
        if f.is_file():
            shutil.copy2(f, dest / f.name)


def missing(dest: Path) -> bool:
    """¿Se intentó la comprobación visual y no dio resultado? (sin página no se intenta)."""
    return (dest / MISSING).is_file()


def read(dest: Path) -> tuple[list[str], list[str]]:
    """(problemas, nombres de las capturas) de la última comprobación guardada en `dest`."""
    report = dest / "visual.json"
    if not report.is_file():
        return [], []
    try:
        found = json.loads(report.read_text())
    except ValueError:
        return [], []
    shots = sorted(p.name for p in dest.glob("visual-*.png"))
    return problems(found if isinstance(found, dict) else {}), shots


def page_map(dest: Path) -> str:
    """MAP-1 (0.116.0): el mapa de páginas de la última verificación, en texto para el QE ("" si no hay)."""
    try:
        pages = json.loads((dest / PAGES).read_text())
    except (OSError, ValueError):
        return ""
    lines = []
    for p in pages if isinstance(pages, list) else []:
        heads = " | ".join(p.get("headings") or [])
        marks = ", ".join(p.get("testids") or [])
        lines.append(f"- {p.get('page')}: «{p.get('title', '')}»; encabezados: {heads or '—'}; "
                     f"marcas data-testid: {marks or '—'}")  # fmt: skip
    return "\n".join(lines)


def page_marks(dest: Path) -> set[str]:
    """MARKS-2 (0.120.0): las marcas data-testid que la app ya tiene (mapa de la última verificación)."""
    try:
        pages = json.loads((dest / PAGES).read_text())
    except (OSError, ValueError):
        return set()
    return (
        {m for p in pages if isinstance(p, dict) for m in p.get("testids") or []}
        if isinstance(pages, list)
        else set()
    )
