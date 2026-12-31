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


class _FakePage:
    """Una página de mentira: cada evaluación devuelve el siguiente (ms, ¿llegó el cambio?, firma)."""

    def __init__(self, polls: list[tuple[float, bool, str]]) -> None:
        self.polls, self.waited = list(polls), 0

    def evaluate(self, script: str) -> list[object]:
        return list(self.polls.pop(0) if len(self.polls) > 1 else self.polls[0])

    def wait_for_timeout(self, ms: int) -> None:
        self.waited += ms


def test_the_factory_wait_counts_the_quiet_time_from_when_the_change_arrived() -> None:
    """KIT-1 (0.174.0, decisión de la persona): cada QE escribía su propia espera y se equivocaba (FACT-79).
    La de la fábrica no puede volver antes de tiempo: la página llevaba 900 ms quieta cuando llega el cambio,
    y aun así espera a que la animación acabe y a 500 ms de reposo contados desde entonces."""
    import pytest

    from factory.quality import qe_kit

    polls = [(1000.0, False, "100"), (1050.0, True, "100"), (1100.0, True, "180"), (1350.0, True, "300"),
             (1700.0, True, "300"), (1900.0, True, "300")]  # fmt: skip
    page = _FakePage(polls)
    assert qe_kit.wait_settled(page, "listo", "ancho") == "300"
    assert len(page.polls) == 1  # no volvió hasta la última lectura: 550 ms quieta tras el último cambio
    with pytest.raises(AssertionError, match="no llegó a cumplirse"):
        qe_kit.wait_settled(_FakePage([(0.0, False, "x"), (20000.0, False, "x")]), "listo")
    with pytest.raises(AssertionError, match="no dejó de cambiar"):
        qe_kit.wait_settled(_FakePage([(0.0, True, "a"), (9000.0, True, "b"), (20000.0, True, "c")]), "listo")


def test_the_factory_helpers_travel_with_the_tests_and_the_qe_knows_them(tmp_path: Path) -> None:
    """KIT-1: el fichero viaja junto a las pruebas (no depende de nada de la fábrica) y la guía lo nombra."""
    from factory.quality import qe_kit

    source = Path(qe_kit.__file__).read_text(encoding="utf-8")
    assert "import factory" not in source and "from factory" not in source
    scope: dict[str, object] = {}
    exec(compile(source, qe_kit.FILE, "exec"), scope)
    kit = next(p for p in PROMPT.read_text(encoding="utf-8").split("\n\n") if "KIT-1" in p)
    for name in ("wait_settled", "changes_during", "table_rows", "text_of", "secure_browser"):
        assert callable(scope[name]) and name in kit
    assert qe_kit.FILE in kit
    harness = (Path(qe_kit.__file__).parent / "container_harness.py").read_text(encoding="utf-8")
    assert "suite / qe_kit.FILE" in harness


def test_offline_tests_open_the_app_as_a_secure_page() -> None:
    """SECURE-1 (0.179.0): FACT-96 y FACT-106 se bloquearon con la app correcta. El navegador abría
    `http://qe-app`, que no es página segura, y desactiva el service worker. El ayudante la abre como
    `localhost`, conserva las opciones del QE y no toca lo que ya es seguro."""
    from factory.quality.qe_kit import secure_browser

    class _Type:
        def launch(self, **kw: object) -> dict[str, object]:
            return kw

    browser, url = secure_browser(_Type(), "http://qe-app:8080/", args=["--lang=es"], headless=True)
    assert url == "http://localhost:8080"
    assert browser == {"args": ["--lang=es", "--host-resolver-rules=MAP localhost qe-app"], "headless": True}
    for safe in ("http://localhost:8080", "https://app.example"):
        assert secure_browser(_Type(), safe) == ({}, safe)
    triage = PROMPT.parent / "qe_triage.md"
    assert all("SECURE-1" in p.read_text(encoding="utf-8") for p in (PROMPT, triage))


def test_whoever_assigns_the_blame_sees_the_app_at_the_moment_of_the_failure(tmp_path: Path) -> None:
    """EYES-1 (0.174.0, decisión de la persona): en FACT-79 la prueba decía «las barras no cambian» y la app
    las había cambiado bien. El verificador solo tenía el mensaje de la prueba y culpó al código cuatro
    rondas; hizo falta reproducirlo a mano en un navegador. La fábrica captura la app en cada fallo (también
    si la prueba cierra su propio contexto en un `finally`) y se la enseña al verificador."""
    from factory.control_plane import workflow
    from factory.quality import container_harness as ch

    plugin = ch.FAILURES_PLUGIN.read_text(encoding="utf-8")
    assert "from factory" not in plugin and "import factory" not in plugin  # viaja solo con las pruebas
    assert "sys.exc_info()" in plugin and "pytest_runtest_makereport" in plugin  # los dos caminos
    harness = Path(ch.__file__).read_text(encoding="utf-8")
    assert "-p fabrica_fallos" in harness and "PYTHONPATH=/qe" in harness

    out, dest = tmp_path / "out", tmp_path / "hidden" / ch.FAILURES_DIR
    (out / ch.FAILURES_DIR).mkdir(parents=True)
    (out / ch.FAILURES_DIR / "test-tc-pir-4-p1.png").write_bytes(b"png")
    ch.collect_failures(out, dest)
    assert [p.name for p in dest.glob("*.png")] == ["test-tc-pir-4-p1.png"]
    (out / ch.FAILURES_DIR / "test-tc-pir-4-p1.png").unlink()
    ch.collect_failures(out, dest)  # la ejecución siguiente no falla: no quedan capturas viejas
    assert not dest.exists()
    source = Path(workflow.__file__).read_text(encoding="utf-8")
    assert (
        "La app en el momento de cada fallo (EYES-1)" in source
        and "at=shots_dir if shots else None" in source
    )
