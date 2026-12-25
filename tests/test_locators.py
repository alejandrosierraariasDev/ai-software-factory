"""LOCATE-1 (0.84.0): las pruebas del QE solo localizan por papel, texto o marcas declaradas."""

import pytest

from factory.control_plane.verifiers.locators import fragile_locators

FRAGILE = [
    'page.locator(".card").count()',  # FACT-23: buscaba tarjetas por clase
    "page.locator('section.card')",
    'page.query_selector_all("[class*=tarjeta]")',
    'page.locator("#figura")',
    'page.locator("main > section")',  # FACT-23: «padre directo común»
    'page.locator("li:nth-child(2)")',
    'page.locator("//div[2]")',
    "page.evaluate(\"document.querySelector('.chart-source')\")",  # FACT-23: DETECT_JS
    "page.evaluate(\"el => el.classList.contains('x')\")",
    'el.get_attribute("class")',
    'page.get_by_test_id("no-declarada")',
    "page.locator('[data-testid=\"tampoco\"]')",
]
ROBUST = [
    'page.get_by_role("table")',
    'page.get_by_text("Fuente: INE")',
    'page.get_by_label("Año")',
    'page.get_by_test_id("tarjeta-cifra")',
    "page.locator('[data-testid=\"tarjeta-cifra\"]')",
    'page.locator("svg")',
    'page.locator("text=IPC 1.7")',
]


@pytest.mark.parametrize("code", FRAGILE)
def test_every_fragile_way_to_locate_is_rejected(code: str) -> None:
    assert fragile_locators([("test_x.py", code)], {"tarjeta-cifra"}), code


@pytest.mark.parametrize("code", ROBUST)
def test_role_text_and_declared_marks_are_accepted(code: str) -> None:
    assert fragile_locators([("test_x.py", code)], {"tarjeta-cifra"}) == []


COMPOSED = [
    'page.get_by_test_id("leyenda-entrada-%s" % sector)',
    'page.get_by_test_id(f"leyenda-entrada-{sector}")',
    'page.get_by_test_id("leyenda-entrada-{}".format(sector))',
    "page.locator('[data-testid=\"leyenda-entrada-%s\"]' % sector)",
]


@pytest.mark.parametrize("code", COMPOSED)
def test_a_mark_composed_with_a_value_counts_as_its_family(code: str) -> None:
    """MARK-FAMILY-1 (0.157.0): FACT-75 se bloqueó con «la marca data-testid "leyenda-entrada-%s" no está en
    developer_view.test_hooks». Una marca compuesta no se podía declarar (no es un nombre válido) y se
    rechazaba siempre. Mismo tipo que MARK-AUTO-1 (FACT-55 y FACT-62): cuenta por su prefijo fijo, y vale si
    está declarada la familia o alguna de sus marcas."""
    from factory.control_plane.verifiers.locators import used_marks

    files = [("test_x.py", code)]
    assert used_marks(files) == {"leyenda-entrada-": "test_x.py"}
    assert fragile_locators(files, {"leyenda-entrada-"}) == []
    assert fragile_locators(files, {"leyenda-entrada-industria"}) == []
    assert fragile_locators(files, {"leyenda"}), "otra marca no vale por la familia"
