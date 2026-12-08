"""Sobre común de los contratos y clasificación de campos (hecho / afirmación / argumento).

Ver contracts/envelope.md. La clase de cada campo decide qué llega a un agente evaluador
(control_plane.firewall): los argumentos nunca, las afirmaciones solo si están verificadas.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field


class FieldClass(StrEnum):
    FACT = "fact"
    CLAIM = "claim"
    ARGUMENT = "argument"


def fact(default: Any = ..., **kw: Any) -> Any:
    """Dato observable (rutas, SHA, IDs, valores medidos)."""
    return Field(default, json_schema_extra={"field_class": FieldClass.FACT.value}, **kw)


def claim(default: Any = ..., **kw: Any) -> Any:
    """Afirmación del productor sobre su propio trabajo: solo cuenta si se verifica."""
    return Field(default, json_schema_extra={"field_class": FieldClass.CLAIM.value}, **kw)


def argument(default: Any = ..., **kw: Any) -> Any:
    """Justificación o persuasión: nunca llega a un evaluador (POL-021)."""
    return Field(default, json_schema_extra={"field_class": FieldClass.ARGUMENT.value}, **kw)


def field_class_of(model: type[BaseModel], name: str) -> FieldClass:
    """Clase de un campo; los campos sin marcar se tratan como hechos."""
    extra = model.model_fields[name].json_schema_extra
    if isinstance(extra, dict) and "field_class" in extra:
        return FieldClass(str(extra["field_class"]))
    return FieldClass.FACT


class Strict(BaseModel):
    """Base de todos los modelos: sin campos desconocidos e inmutable."""

    model_config = ConfigDict(extra="forbid", frozen=True)


Provenance = Literal["harness", "ci", "script", "llm", "human", "control_plane"]
ContractStatus = Literal["DRAFT", "SUBMITTED", "APPROVED", "REJECTED", "SUPERSEDED"]


class Producer(Strict):
    agent: str
    model: str | None = None
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4()))  # sesión nueva (POL-023)


class ChangeEntry(Strict):
    id: str
    change: Literal["added", "removed", "modified"]
    kind: Literal["editorial", "semantic"] = "semantic"


class Envelope(Strict):
    contract_type: str
    contract_id: str
    version: int = 1
    work_item: str
    slice_id: str | None = None
    produced_by: Producer
    status: ContractStatus = "SUBMITTED"
    references: list[str] = Field(default_factory=list)  # "C04-PROJ-1@2"
    supersedes: str | None = None
    change_summary: list[ChangeEntry] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def ref(self) -> str:
        return f"{self.contract_id}@{self.version}"


class Contract(Strict):
    """Todo contrato = sobre + payload tipado."""

    CONTRACT_TYPE: ClassVar[str] = ""
    envelope: Envelope

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)

    def content_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode()).hexdigest()
