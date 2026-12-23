"""LOCATE-1 (0.84.0): las pruebas del QE no localizan por detalles internos de la página.

En FACT-16, 7 de 8 bloqueos salieron de pruebas que buscaban por un nombre de estilo (clase CSS) o por la
posición en el árbol, cosas que la spec no pide. El código estaba bien y el Arquitecto gastaba 1 h cada vez.
Las pruebas solo pueden localizar por papel accesible, texto visible o una marca `data-testid` declarada en
`developer_view.test_hooks`, que el Developer recibe y pone.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_CALL = re.compile(
    r"(?:locator|query_selector(?:_all)?|wait_for_selector|querySelector(?:All)?|closest|"
    r"eval_on_selector(?:_all)?|\$\$?eval)\(\s*[fr]?(['\"`])(.*?)\1",
    re.S,
)
_FRAGILE_CSS = (
    (re.compile(r"(?<![\d\s=])\.[A-Za-z_-]|(?:^|[\s>+~,(])\.[A-Za-z_-]"), "un nombre de estilo (clase CSS)"),
    (re.compile(r"\[\s*class\b"), "un nombre de estilo (clase CSS)"),
    (re.compile(r"#[A-Za-z_-]"), "un id interno"),
    (re.compile(r":nth-(?:child|of-type|last-child)|:first-child|:last-child"), "la posición en la página"),
    (re.compile(r"(?<![=\-])>(?!=)"), "la estructura (hijo directo)"),
    (re.compile(r"^\s*(?://|xpath=)"), "una ruta XPath"),
)
_FRAGILE_CODE = re.compile(r"\bclassList\b|\bclassName\b|get_attribute\(\s*['\"]class['\"]")
_HOOK_USE = re.compile(
    r"get_by_test_id\(\s*[fr]?['\"]([^'\"]+)['\"]|data-testid\s*[~^$*|]?=\s*\\?['\"]?([A-Za-z0-9_-]+)"
)

RULE = (
    "Localiza solo por papel accesible (get_by_role), texto visible (get_by_text, get_by_label) o una "
    "marca data-testid declarada en developer_view.test_hooks (el Developer la recibe y la pone). "
    "Nunca por clase CSS, id, posición ni estructura: la spec no los fija y el código puede estar bien."
)


def used_marks(files: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Marcas data-testid que usan las pruebas `(ruta, contenido)`, con el primer fichero que usa cada una."""
    out: dict[str, str] = {}
    for path, content in files:
        for m in _HOOK_USE.finditer(content):
            out.setdefault(m.group(1) or m.group(2), path)
    return out


def fragile_locators(files: Iterable[tuple[str, str]], hooks: set[str]) -> list[str]:
    """Problemas de localización en las pruebas `(ruta, contenido)`; vacío si todo es robusto."""
    problems: list[str] = []
    for path, content in files:
        for m in _CALL.finditer(content):
            selector = m.group(2)
            if "data-testid" in selector or selector.lstrip().startswith("text="):
                continue
            for pattern, why in _FRAGILE_CSS:
                if pattern.search(selector):
                    problems.append(f"{path}: «{selector[:80]}» localiza por {why}")
                    break
        if m2 := _FRAGILE_CODE.search(content):
            problems.append(f"{path}: «{m2.group(0)}» mira un nombre de estilo (clase CSS)")
        for m3 in _HOOK_USE.finditer(content):
            hook = m3.group(1) or m3.group(2)
            if hook not in hooks:
                problems.append(f"{path}: la marca data-testid «{hook}» no está en developer_view.test_hooks")
    return [f"LOCATE-1 {p}. {RULE}" for p in dict.fromkeys(problems)]
