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


def test_the_qe_is_told_how_to_wait_for_a_change_without_measuring_too_early() -> None:
    """WAIT-1 (0.170.0): FACT-79 se bloqueó cuatro rondas con la app correcta. La espera de la prueba leía
    «cuánto llevan quietas las barras» y después si el año ya había cambiado: el cambio entraba entre las
    dos lecturas, la espera volvía con la animación recién empezada y la prueba decía que nada se movía.
    Quien escribe las pruebas sabe cómo esperar, y quien reparte la culpa reconoce el síntoma."""
    prompts = PROMPT.parent
    wait = next(p for p in PROMPT.read_text(encoding="utf-8").split("\n\n") if "WAIT-1" in p)
    assert "comprueba primero que el cambio ya llegó" in wait and "una sola evaluación" in wait
    assert "antes de comprobar la condición" in wait  # el porqué: la lectura vieja es la que engaña
    triage = next(
        p for p in (prompts / "qe_triage.md").read_text(encoding="utf-8").split("\n\n") if "WAIT-1" in p
    )
    assert "antes de tiempo" in triage and "`tests`" in triage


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


def test_tests_already_saved_one_level_too_deep_are_put_back(tmp_path: Path) -> None:
    """PATH-2 (0.167.0): PATH-1 solo arregla lo que el QE entregue desde ahora. Las pruebas de FACT-79 ya
    estaban guardadas en `blackbox/blackbox/`: al retomar la tarea se suben a su sitio (lo nuevo manda sobre
    un fichero viejo del mismo nombre)."""
    from factory.workspace import GitWorkspace

    hidden = tmp_path / "hidden"
    deep = hidden / "blackbox" / "blackbox"
    (deep / "doubles").mkdir(parents=True)
    (deep / "doubles" / "ine_mcp.py").write_text("doble")
    (deep / "test_x.py").write_text("prueba")
    (deep / "app.env.json").write_text("nuevo")
    (hidden / "blackbox" / "app.env.json").write_text("viejo")
    (hidden / "visual").mkdir()
    (hidden / "visual" / "pages.json").write_text("[]")
    (tmp_path / "repo").mkdir()
    GitWorkspace(tmp_path / "repo", hidden, {})
    found = sorted(str(f.relative_to(hidden)) for f in hidden.rglob("*") if f.is_file())
    assert found == ["blackbox/app.env.json", "blackbox/doubles/ine_mcp.py", "blackbox/test_x.py",
                     "visual/pages.json"]  # fmt: skip
    assert (hidden / "blackbox" / "app.env.json").read_text() == "nuevo"
    GitWorkspace(tmp_path / "repo", hidden, {})  # sin nada anidado, no toca nada
    assert sorted(str(f.relative_to(hidden)) for f in hidden.rglob("*") if f.is_file()) == found


def test_a_criterion_checks_one_thing_so_small_parts_are_really_small() -> None:
    """SMALL-2 (0.173.0, decisión de la persona): FACT-79 cumplía el máximo de 4 criterios (SMALL-1), pero
    uno juntaba «se ve el aviso» con «los selectores funcionan a tres anchos» y la historia añadía caché y
    contrato de datos: salieron 7 requisitos, 117 USD y 12 bloqueos, frente a los 20 USD de una parte normal.
    El tope cuenta comprobaciones, no frases."""
    text = (PROMPT.parent / "po_triage.md").read_text(encoding="utf-8")
    rule = next(line for line in text.splitlines() if "SMALL-2" in line)
    assert "una sola cosa" in rule and "son dos criterios" in rule and "son dos entregas" in rule
    numbered = [line.split(".")[0] for line in text.splitlines() if line[:1].isdigit() and line[1:2] == "."]
    assert numbered == [str(n) for n in range(1, len(numbered) + 1)]  # las reglas siguen numeradas
