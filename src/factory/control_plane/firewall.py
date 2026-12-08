"""Context Firewall (P2): lo que un agente evaluador puede ver de un contrato ajeno.

- `argument` → nunca se entrega (POL-021).
- `claim`    → solo si su ruta está en `verified_claims` (comprobada por un Contract Verifier).
- `fact`     → siempre.
Ver control-plane/context-firewall.md.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from factory.contracts.base import FieldClass, field_class_of


def evaluator_view(model: BaseModel, verified_claims: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Vista de un contrato para un agente que lo va a evaluar."""
    return _strip(model, "", verified_claims)


def _strip(model: BaseModel, prefix: str, verified: frozenset[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in type(model).model_fields:
        path = f"{prefix}{name}"
        cls = field_class_of(type(model), name)
        if cls is FieldClass.ARGUMENT:
            continue
        if cls is FieldClass.CLAIM and path not in verified:
            continue
        out[name] = _value(getattr(model, name), f"{path}.", verified)
    return out


def _value(value: Any, prefix: str, verified: frozenset[str]) -> Any:
    if isinstance(value, BaseModel):
        return _strip(value, prefix, verified)
    if isinstance(value, list | tuple):
        return [_value(v, prefix, verified) for v in value]
    if isinstance(value, dict):
        return {k: _value(v, prefix, verified) for k, v in value.items()}
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
