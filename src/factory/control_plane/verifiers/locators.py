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


_COMPOSED = re.compile(r"^([a-z0-9][a-z0-9-]*?)(?:%[sd]|\{)")


def family(mark: str) -> str | None:
    """MARK-FAMILY-1 (0.157.0): el prefijo fijo de una marca que la prueba compone con un valor
    («leyenda-entrada-%s», «fila-{i}»). None si la marca es literal."""
    m = _COMPOSED.match(mark)
    return m.group(1) if m else None


def _mark(m: re.Match[str]) -> str:
    raw = m.group(1) or m.group(2)
    return family(raw) or raw


def declared(mark: str, hooks: set[str]) -> bool:
    """Una marca vale si está declarada; una familia (acaba en «-»), si lo está ella o alguna de las suyas."""
    return mark in hooks or (mark.endswith("-") and any(h.startswith(mark) for h in hooks))


def used_marks(files: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Marcas data-testid que usan las pruebas `(ruta, contenido)`, con el primer fichero que usa cada una.
    Una marca compuesta cuenta por su prefijo fijo (MARK-FAMILY-1)."""
    out: dict[str, str] = {}
    for path, content in files:
        for m in _HOOK_USE.finditer(content):
            out.setdefault(_mark(m), path)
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
            hook = _mark(m3)
            if not declared(hook, hooks):
                problems.append(f"{path}: la marca data-testid «{hook}» no está en developer_view.test_hooks")
    return [f"LOCATE-1 {p}. {RULE}" for p in dict.fromkeys(problems)]
