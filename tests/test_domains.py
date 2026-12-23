"""DOMAIN-1 (0.136.0, decisión de la persona): la calidad se adapta al dominio de negocio del producto."""

from __future__ import annotations

from factory.quality import domains
from factory.quality.presets import GREENFIELD_STANDARD, missing_test_types, tools_for


def test_each_domain_adds_tests_and_only_the_internal_tool_lowers_the_floor() -> None:
    """Solo «herramienta interna» baja del estándar, y solo con tipos que existen; el resto solo añade."""
    standard = {t for types in GREENFIELD_STANDARD.values() for t in types}
    for key, d in domains.DOMAINS.items():
        assert d.skips <= standard, key
        assert not d.skips or key == "interna", f"{key} no puede bajar del estándar"
        assert d.required or d.skips, f"{key} no cambia nada"
        assert not set(d.required) & standard, f"{key} repite un tipo del estándar"
    assert domains.required(None) == {} and domains.skips(None) == frozenset()


def test_the_internal_tool_skips_the_hardest_checks_and_stays_valid() -> None:
    stacks = ["typescript"]
    full = {t.test_type for t in tools_for(stacks)}  # type: ignore[arg-type]
    light = {t.test_type for t in tools_for(stacks, "interna")}  # type: ignore[arg-type]
    assert domains.skips("interna") & full  # quita algo que de verdad estaba
    assert not domains.skips("interna") & light
    assert missing_test_types(stacks, "interna") == missing_test_types(stacks)  # type: ignore[arg-type]
    assert {t.test_type for t in tools_for(stacks, "datos_publicos")} == full  # type: ignore[arg-type]


def test_uncovered_lists_what_no_case_declares() -> None:
    gaps = domains.uncovered("datos_publicos", {"source_fidelity", "provenance"})
    assert set(gaps) == {"missing_data", "units_and_periods"}
