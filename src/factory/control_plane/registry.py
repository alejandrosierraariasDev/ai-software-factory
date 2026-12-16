"""Contract Registry sobre SQLite: contratos inmutables por versión, eventos y accesos.

- Un contrato publicado no se modifica: los cambios son versiones nuevas.
- Cada sesión de agente es única (POL-023): reutilizar un session_id es un error.
- Cada decisión del orquestador se registra con el hash de su entrada (replay test).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from factory.contracts.base import Contract
from factory.contracts.models import CONTRACT_TYPES

C = TypeVar("C", bound=Contract)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS contracts (
    contract_id   TEXT NOT NULL,
    version       INTEGER NOT NULL,
    contract_type TEXT NOT NULL,
    work_item     TEXT NOT NULL,
    slice_id      TEXT,
    producer      TEXT NOT NULL,
    session_id    TEXT NOT NULL UNIQUE,
    content_hash  TEXT NOT NULL,
    content       TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (contract_id, version)
);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    work_item   TEXT NOT NULL,
    kind        TEXT NOT NULL,
    input_hash  TEXT NOT NULL,
    rule_id     TEXT,
    payload     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS access_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        TEXT NOT NULL,
    agent     TEXT NOT NULL,
    session_id TEXT NOT NULL,
    contract_ref TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS freezes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    product    TEXT NOT NULL,
    branch     TEXT NOT NULL,
    rule_id    TEXT NOT NULL,
    reason     TEXT NOT NULL,
    fix_item   TEXT,
    opened_at  TEXT NOT NULL,
    closed_at  TEXT,
    closed_by  TEXT
);
CREATE TABLE IF NOT EXISTS baselines (
    product    TEXT NOT NULL,
    branch     TEXT NOT NULL,
    metrics    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (product, branch)
);
"""


class RegistryError(RuntimeError):
    pass


def hash_input(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


class Registry:
    def __init__(self, path: Path | str = ":memory:") -> None:
        # PAR-1 (0.88.0): dos partes en paralelo escriben a la vez; se espera al otro en vez de fallar
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=60)
        self.db.executescript(_SCHEMA)

    # ---------------------------------------------------------------- contratos
    def publish(self, contract: Contract) -> str:
        env = contract.envelope
        if env.contract_type != contract.CONTRACT_TYPE:
            raise RegistryError(
                f"El sobre dice {env.contract_type} pero el contrato es {contract.CONTRACT_TYPE}"
            )
        try:
            with self.db:
                self.db.execute(
                    "INSERT INTO contracts VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        env.contract_id,
                        env.version,
                        env.contract_type,
                        env.work_item,
                        env.slice_id,
                        env.produced_by.agent,
                        env.produced_by.session_id,
                        contract.content_hash(),
                        contract.canonical_json(),
                        env.created_at.isoformat(),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise RegistryError(f"No se puede publicar {env.ref}: {exc}") from exc
        return env.ref

    def get(self, contract_id: str, version: int | None = None) -> Contract:
        if version is None:
            row = self.db.execute(
                "SELECT contract_type, content FROM contracts "
                "WHERE contract_id=? ORDER BY version DESC LIMIT 1",
                (contract_id,),
            ).fetchone()
        else:
            row = self.db.execute(
                "SELECT contract_type, content FROM contracts WHERE contract_id=? AND version=?",
                (contract_id, version),
            ).fetchone()
        if row is None:
            raise RegistryError(f"No existe {contract_id}@{version or 'latest'}")
        return CONTRACT_TYPES[row[0]].model_validate_json(row[1])

    def get_typed(self, cls: type[C], contract_id: str, version: int | None = None) -> C:
        c = self.get(contract_id, version)
        if not isinstance(c, cls):
            raise RegistryError(f"{contract_id} no es {cls.__name__}")
        return c

    def next_version(self, contract_id: str) -> int:
        row = self.db.execute(
            "SELECT MAX(version) FROM contracts WHERE contract_id=?", (contract_id,)
        ).fetchone()
        return int(row[0] or 0) + 1

    # ---------------------------------------------------------------- eventos
    def log_event(self, work_item: str, kind: str, data: dict[str, Any], rule_id: str | None = None) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO events (at, work_item, kind, input_hash, rule_id, payload) VALUES (?,?,?,?,?,?)",
                (
                    datetime.now(UTC).isoformat(),
                    work_item,
                    kind,
                    hash_input(data),
                    rule_id,
                    json.dumps(data, sort_keys=True, default=str),
                ),
            )

    def events(self, work_item: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT at, kind, rule_id, input_hash, payload FROM events WHERE work_item=? ORDER BY id",
            (work_item,),
        ).fetchall()
        return [
            {"at": a, "kind": k, "rule_id": r, "input_hash": h, "data": json.loads(p)}
            for a, k, r, h, p in rows
        ]

    def events_of_kind(self, kind: str, *, since: str = "") -> list[dict[str, Any]]:
        """Eventos de un tipo en todos los items, desde una fecha ISO (p. ej. lo aplazado a pro, SKIP-2)."""
        rows = self.db.execute(
            "SELECT at, work_item, payload FROM events WHERE kind=? AND at>=? ORDER BY id", (kind, since)
        ).fetchall()
        return [{"at": a, "item": w, "data": json.loads(p)} for a, w, p in rows]

    def last_payload(self, work_item: str, kind: str) -> dict[str, Any] | None:
        """Contenido del último evento de ese tipo para un item (o None)."""
        row = self.db.execute(
            "SELECT payload FROM events WHERE work_item=? AND kind=? ORDER BY id DESC LIMIT 1",
            (work_item, kind),
        ).fetchone()
        return dict(json.loads(row[0])) if row else None

    def worked_seconds(self, work_item: str) -> float:
        """Segundos de trabajo real apuntados para un ticket (eventos `work_time`)."""
        row = self.db.execute(
            "SELECT COALESCE(SUM(json_extract(payload, '$.seconds')), 0) FROM events "
            "WHERE work_item=? AND kind='work_time'",
            (work_item,),
        ).fetchone()
        return float(row[0])

    # ---------------------------------------------------------------- accesos (blind-first)
    def log_access(self, agent: str, session_id: str, contract_ref: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO access_log (at, agent, session_id, contract_ref) VALUES (?,?,?,?)",
                (datetime.now(UTC).isoformat(), agent, session_id, contract_ref),
            )

    # ------------------------------------------------------------------ parada de línea (dev congelado)
    def open_freeze(
        self, product: str, *, rule_id: str, reason: str, fix_item: str | None = None, branch: str = "dev"
    ) -> None:
        if self.active_freeze(product, branch):
            return
        with self.db:
            self.db.execute(
                "INSERT INTO freezes (product, branch, rule_id, reason, fix_item, opened_at) "
                "VALUES (?,?,?,?,?,?)",
                (product, branch, rule_id, reason, fix_item, datetime.now(UTC).isoformat()),
            )

    def active_freeze(self, product: str, branch: str = "dev") -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT rule_id, reason, fix_item, opened_at FROM freezes "
            "WHERE product=? AND branch=? AND closed_at IS NULL ORDER BY id DESC LIMIT 1",
            (product, branch),
        ).fetchone()
        return (
            None
            if row is None
            else dict(zip(("rule_id", "reason", "fix_item", "opened_at"), row, strict=True))
        )

    def close_freeze(self, product: str, *, closed_by: str, branch: str = "dev") -> None:
        with self.db:
            self.db.execute(
                "UPDATE freezes SET closed_at=?, closed_by=? "
                "WHERE product=? AND branch=? AND closed_at IS NULL",
                (datetime.now(UTC).isoformat(), closed_by, product, branch),
            )

    # ------------------------------------------------------------------ referencias de los trinquetes
    def baseline(self, product: str, branch: str = "dev") -> dict[str, float]:
        row = self.db.execute(
            "SELECT metrics FROM baselines WHERE product=? AND branch=?", (product, branch)
        ).fetchone()
        return {} if row is None else dict(json.loads(row[0]))

    def save_baseline(self, product: str, metrics: dict[str, float], branch: str = "dev") -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO baselines (product, branch, metrics, updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(product, branch) DO UPDATE SET "
                "metrics=excluded.metrics, updated_at=excluded.updated_at",
                (product, branch, json.dumps(metrics, sort_keys=True), datetime.now(UTC).isoformat()),
            )
