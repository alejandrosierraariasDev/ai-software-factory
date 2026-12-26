"""Cómo lee el QE el texto de la página en sus pruebas: dos fallos de prueba que bloquearon tareas."""

from pathlib import Path

PROMPT = Path(__file__).parents[1] / "src" / "factory" / "agents" / "prompts" / "qe_strategy.md"


def test_the_qe_is_told_how_to_read_text_without_breaking_its_own_tests() -> None:
    """SVG-TEXT-1 (0.154.0): FACT-70 se bloqueó porque la prueba leía un `<text>` de SVG con `inner_text()`.
    CELL-TEXT-1 (0.165.0): el consejo de usar `text_content()` se aplicó a una tabla en FACT-79, donde junta
    las celdas («0-4395.321395.338»); la prueba no pudo separar las cifras, las dio por ausentes y la tarea
    se bloqueó con la app correcta. Los dos consejos van juntos: cada uno dice dónde vale y dónde no."""
    text = PROMPT.read_text(encoding="utf-8")
    svg = next(p for p in text.split("\n\n") if "SVG-TEXT-1" in p)
    cells = next(p for p in text.split("\n\n") if "CELL-TEXT-1" in p)
    assert "text_content()" in svg and "inner_text()" in svg
    assert "tabla" in cells and "all_text_contents()" in cells and "inner_text()" in cells
    assert "sin nada entre ellos" in cells  # el porqué, para que no se aplique a ciegas


def test_a_test_path_that_repeats_its_suite_does_not_hide_the_doubles() -> None:
    """PATH-1 (0.166.0): en FACT-79 el QE devolvió `blackbox/test_….py` y `blackbox/doubles/ine_mcp.py` con
    suite «blackbox»: quedaron en `blackbox/blackbox/`, la herramienta no encontró los dobles, ninguna prueba
    se ejecutó («falta QE_DOUBLE_INE_MCP») y se culpó al Developer. La ruta es relativa a su suite."""
    from factory.agents.outputs import HiddenTestFile

    cases = {
        ("blackbox", "blackbox/doubles/ine_mcp.py"): "doubles/ine_mcp.py",
        ("blackbox", "./blackbox/blackbox/test_x.py"): "test_x.py",
        ("blackbox", "test_x.py"): "test_x.py",
        ("blackbox", "blackbox_utils.py"): "blackbox_utils.py",  # solo la carpeta, no un nombre parecido
        ("native", "native/src/a.test.ts"): "src/a.test.ts",
        ("native", "blackbox/a.test.ts"): "blackbox/a.test.ts",  # la carpeta de otra suite no se toca
    }
    for (suite, given), expected in cases.items():
        assert HiddenTestFile(path=given, content="", suite=suite).path == expected, given
