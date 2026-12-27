"""Capturas de la app en el momento en que una prueba de caja negra falla (EYES-1, 0.174.0).

La fábrica copia este fichero junto a las pruebas del QE como `fabrica_fallos.py` y pytest lo carga como
plugin. No importa nada de la fábrica. En FACT-79 la prueba decía «las barras no cambian» y la app las había
cambiado bien: quien repartía la culpa solo tenía el mensaje de la prueba, nunca lo que la app mostraba.

Dos caminos, porque las pruebas abren la página de dos maneras:
- con la `page` de pytest-playwright: se captura al fallar la prueba;
- con un contexto propio que cierran en un `finally`: se captura justo antes de cerrarlo, si se está cerrando
  mientras se propaga un fallo.
"""

import os
import re
import sys
from pathlib import Path
from typing import Any

import pytest

FILE = "fabrica_fallos.py"
FOLDER = "failures"
MAX_SHOTS = 6
_OUT = Path(os.environ.get("QE_FAILURES_DIR", "/out/" + FOLDER))
_state: dict[str, Any] = {"test": "", "shots": 0}


def _shoot(page: Any, tag: str) -> None:
    if _state["shots"] >= MAX_SHOTS:
        return
    try:
        _OUT.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^a-zA-Z0-9]+", "-", _state["test"]).strip("-")[-70:] or "prueba"
        _state["shots"] += 1
        page.screenshot(path=str(_OUT / f"{name}-{tag}{_state['shots']}.png"), full_page=True, timeout=5000)
    except Exception:
        pass  # una captura ayuda a entender el fallo; nunca lo cambia


def pytest_configure(config: Any) -> None:
    try:
        from playwright.sync_api import BrowserContext  # type: ignore[import-not-found]
    except Exception:
        return
    if getattr(BrowserContext, "_fabrica_fallos", False):
        return
    close = BrowserContext.close

    def closing(self: Any, *args: Any, **kwargs: Any) -> Any:
        if sys.exc_info()[0] is not None:  # se cierra mientras se propaga el fallo de la prueba
            for page in list(self.pages):
                _shoot(page, "p")
        return close(self, *args, **kwargs)

    BrowserContext.close = closing
    BrowserContext._fabrica_fallos = True


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: Any) -> None:
    _state["test"] = item.name


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: Any, call: Any) -> Any:
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" and report.failed:
        page = getattr(item, "funcargs", {}).get("page")
        if page is not None:
            _shoot(page, "p")
