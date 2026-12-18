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

TEST_SOURCE = f'''"""Comprobación visual de la fábrica (VISUAL-1). No la escribe el QE."""
import json
import os
from pathlib import Path

CHECK_JS = {CHECK_JS!r}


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
    files = [out / "visual.json", *(out / f"visual-{w}.png" for w in WIDTHS)]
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
