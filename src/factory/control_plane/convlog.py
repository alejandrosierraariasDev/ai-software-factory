"""Registro de conversaciones (0.26.0): lo que se dicen los agentes y el orquestador, fuera de Jira.

Un fichero por historia en `<FACTORY_HOME>/conversaciones/<clave>.log`, en texto, que viaja con el estado
cifrado de la nube. Cada línea también sale por la terminal (el registro de la vuelta en GitHub Actions),
recortada. Se lee con `factory conversaciones <clave>`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

FOLDER = "conversaciones"
PROMPT_LIMIT = 12_000  # lo que se guarda del mensaje a un agente (las fuentes enteras, en el registro)
OUTPUT_LIMIT = 30_000
FILE_LIMIT = 8_000_000  # pasado este tamaño se conserva la parte final
TERMINAL_LIMIT = 240


def _cut(text: str, limit: int) -> str:
    rest = len(text) - limit
    return text if rest <= 0 else text[:limit] + f"\n… (recortado: {rest} caracteres más)"


@dataclass
class ConversationLog:
    home: Path
    echo: Callable[[str], None] = print

    def path(self, key: str) -> Path:
        return self.home / FOLDER / f"{key}.log"

    def write(self, key: str, who: str, text: str, *, terminal: str | None = None) -> None:
        now = datetime.now(ZoneInfo("Europe/Madrid")).strftime("%d/%m %H:%M:%S")
        f = self.path(key)
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as out:
            out.write(f"\n===== {now} · {key} · {who}\n{text.rstrip()}\n")
        if f.stat().st_size > FILE_LIMIT:
            data = f.read_bytes()[-FILE_LIMIT // 2 :]
            f.write_bytes(b"(principio recortado)\n" + data)
        line = " ".join((terminal if terminal is not None else text).split())
        self.echo(f"[{key}] {who}: {line[:TERMINAL_LIMIT]}")

    def note(self, key: str, text: str) -> None:
        self.write(key, "orquestador", text)

    def agent(self, key: str, role: str, model: str, prompt: str, output: Any) -> None:
        body = output.model_dump(mode="json") if hasattr(output, "model_dump") else output
        answer = json.dumps(body, ensure_ascii=False, indent=1, default=str)
        self.write(
            key,
            f"{role} ({model})",
            f"--- recibe\n{_cut(prompt, PROMPT_LIMIT)}\n--- responde\n{_cut(answer, OUTPUT_LIMIT)}",
            terminal=f"responde ({len(answer)} caracteres)",
        )

    def failure(self, key: str, role: str, model: str, prompt: str, error: str) -> None:
        self.write(
            key, f"{role} ({model})", f"--- recibe\n{_cut(prompt, PROMPT_LIMIT)}\n--- falla\n{error}",
            terminal=f"falla: {error}",
        )  # fmt: skip

    def read(self, key: str) -> str:
        f = self.path(key)
        return f.read_text(encoding="utf-8") if f.is_file() else ""
