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
