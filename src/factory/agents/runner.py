"""AgentRunner: la única puerta por la que el orquestador invoca a un agente con IA.

- `ClaudeCodeRunner`: Claude Code en modo no interactivo (`claude -p`) con la suscripción.
- `FakeRunner`: respuestas programadas, para tests y para probar el flujo sin gastar.
Cambiar a Agent SDK con clave de API = añadir otra implementación de `AgentRunner`.

Cada llamada es una sesión NUEVA y no persistida (P2 / POL-023).
"""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError


@dataclass(frozen=True)
class AgentCall:
    role: str
    model: str
    prompt: str
    output_model: type[BaseModel]
    system_prompt: str = ""
    effort: str | None = None
    allowed_tools: Sequence[str] = ()
    disallowed_tools: Sequence[str] = ()
    cwd: Path | None = None
    write_allowed_paths: Sequence[
        str
    ] = ()  # si no está vacío, se instala el hook que bloquea escrituras fuera
    timeout_s: int = 1800
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class AgentResult:
    output: BaseModel
    session_id: str
    model: str
    cost_usd: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)


class AgentError(RuntimeError):
    """Fallo de infraestructura o salida no válida (lo trata el Exception Handler)."""

    def __init__(self, message: str, *, kind: str) -> None:
        super().__init__(message)
        self.kind = kind  # "infra" | "invalid_output"


class AgentRunner(Protocol):
    def run(self, call: AgentCall) -> AgentResult: ...


# Palabras propias de la fábrica que viajan en el esquema de Pydantic (p. ej. la clase de cada campo
# para el cortafuegos de contexto). Claude Code valida el esquema en modo estricto y no las admite.
_FACTORY_KEYWORDS = frozenset({"field_class"})


def cli_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Esquema JSON de la salida, sin las anotaciones internas de la fábrica."""

    def clean(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: clean(v) for k, v in node.items() if k not in _FACTORY_KEYWORDS}
        if isinstance(node, list):
            return [clean(v) for v in node]
        return node

    return clean(model.model_json_schema())  # type: ignore[no-any-return]


# ---------------------------------------------------------------------------- Claude Code
class ClaudeCodeRunner:
    def __init__(self, executable: str = "claude", python: str = sys.executable) -> None:
        self.executable = executable
        self.python = python

    def build_command(self, call: AgentCall) -> list[str]:
        schema = json.dumps(cli_schema(call.output_model))
        cmd = [
            self.executable,
            "-p",
            "--output-format",
            "json",
            "--json-schema",
            schema,
            "--model",
            call.model,
            "--session-id",
            call.session_id,
            "--no-session-persistence",
            "--strict-mcp-config",
            "--permission-mode",
            "dontAsk",
        ]
        if call.effort:
            cmd += ["--effort", call.effort]
        if call.system_prompt:
            cmd += ["--system-prompt", call.system_prompt]
        if call.allowed_tools:
            cmd += ["--allowedTools", ",".join(call.allowed_tools)]
        if call.disallowed_tools:
            cmd += ["--disallowedTools", ",".join(call.disallowed_tools)]
        if call.write_allowed_paths:
            cmd += ["--settings", json.dumps(self.guard_settings(call.write_allowed_paths))]
        return cmd

    def guard_settings(self, allowed: Sequence[str]) -> dict[str, Any]:
        """Hook PreToolUse que bloquea escrituras fuera de los ficheros permitidos (P0)."""
        args = " ".join(f"--allow {json.dumps(p)}" for p in allowed)
        command = f"{self.python} -m factory.agents.guard {args}"
        return {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Edit|Write|MultiEdit|NotebookEdit",
                        "hooks": [{"type": "command", "command": command}],
                    }
                ]
            }
        }

    def run(self, call: AgentCall) -> AgentResult:
        try:
            proc = subprocess.run(
                self.build_command(call),
                input=call.prompt,
                capture_output=True,
                text=True,
                cwd=call.cwd,
                timeout=call.timeout_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise AgentError(f"No se pudo ejecutar Claude Code: {exc}", kind="infra") from exc
        if proc.returncode != 0:
            raise AgentError(f"claude -p terminó con {proc.returncode}: {proc.stderr[-2000:]}", kind="infra")
        return parse_claude_output(proc.stdout, call)


def parse_claude_output(stdout: str, call: AgentCall) -> AgentResult:
    try:
        raw = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise AgentError(f"La salida de Claude Code no es JSON: {exc}", kind="invalid_output") from exc
    if raw.get("is_error"):
        raise AgentError(f"Claude Code devolvió un error: {raw.get('result')}", kind="infra")
    data = raw.get("structured_output")
    if data is None:
        try:
            data = json.loads(raw.get("result", ""))
        except (TypeError, json.JSONDecodeError) as exc:
            raise AgentError("Sin salida estructurada", kind="invalid_output") from exc
    try:
        output = call.output_model.model_validate(data)
    except ValidationError as exc:
        raise AgentError(f"La salida no cumple el esquema: {exc}", kind="invalid_output") from exc
    return AgentResult(
        output=output,
        session_id=call.session_id,
        model=call.model,
        cost_usd=raw.get("total_cost_usd"),
        raw=raw,
    )


# ---------------------------------------------------------------------------- Fake
Responder = Callable[[AgentCall], BaseModel | dict[str, Any]]


class FakeRunner:
    """Devuelve, por rol, las respuestas programadas en orden. Registra cada llamada."""

    def __init__(self, script: dict[str, list[Responder | BaseModel | dict[str, Any]]]) -> None:
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list[AgentCall] = []

    def run(self, call: AgentCall) -> AgentResult:
        self.calls.append(call)
        queue = self.script.get(call.role)
        if not queue:
            raise AgentError(f"FakeRunner sin respuesta para el rol {call.role}", kind="infra")
        item = queue.pop(0)
        value = item(call) if callable(item) else item
        try:
            output = (
                value
                if isinstance(value, call.output_model)
                else call.output_model.model_validate(
                    value.model_dump() if isinstance(value, BaseModel) else value
                )
            )
        except ValidationError as exc:
            raise AgentError(f"Salida no válida: {exc}", kind="invalid_output") from exc
        return AgentResult(output=output, session_id=call.session_id, model=call.model)


class DockerClaudeRunner(ClaudeCodeRunner):
    """Ejecuta cada agente en un contenedor desechable.

    - Solo se monta el repositorio del producto: escritura si el rol puede escribir, si no, solo lectura.
    - Los tests ocultos del QE y la base de datos de la fábrica nunca se montan.
    - Sin capacidades de Linux, raíz de solo lectura, límites de memoria, CPU y procesos.
    - Las credenciales de Claude Code (suscripción) se montan en solo lectura.
    """

    def __init__(
        self,
        image: str = "factory-agent:latest",
        *,
        docker: str = "docker",
        credentials: Path | None = None,
        memory: str = "4g",
        cpus: str = "2",
        network: str = "bridge",
    ) -> None:
        super().__init__(executable="claude", python="python")
        self.image = image
        self.docker = docker
        self.credentials = credentials or Path.home() / ".claude" / ".credentials.json"
        self.memory, self.cpus, self.network = memory, cpus, network

    def docker_command(self, call: AgentCall) -> list[str]:
        import os

        writable = bool(call.write_allowed_paths)
        cmd = [
            self.docker,
            "run",
            "--rm",
            "-i",
            "--network",
            self.network,
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=512m",
            "--tmpfs",
            f"/home/agent:rw,size=256m,uid={os.getuid()},gid={os.getgid()}",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "--memory",
            self.memory,
            "--cpus",
            self.cpus,
            "--pids-limit",
            "512",
            "--label",
            f"factory.role={call.role}",
            "--label",
            f"factory.session={call.session_id}",
            "-e",
            "HOME=/home/agent",
        ]
        if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
            # En la nube: token de la suscripción. Solo el NOMBRE va en la orden; el valor lo hereda Docker.
            cmd += ["-e", "CLAUDE_CODE_OAUTH_TOKEN"]
        else:
            cmd += ["-v", f"{self.credentials}:/home/agent/.claude/.credentials.json:ro"]
        if call.cwd is not None:
            cmd += ["-v", f"{call.cwd}:/work:{'rw' if writable else 'ro'}", "-w", "/work"]
        return [*cmd, self.image, *self.build_command(call)]

    def run(self, call: AgentCall) -> AgentResult:
        try:
            proc = subprocess.run(
                self.docker_command(call),
                input=call.prompt,
                capture_output=True,
                text=True,
                timeout=call.timeout_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise AgentError(f"No se pudo ejecutar el contenedor del agente: {exc}", kind="infra") from exc
        if proc.returncode != 0:
            raise AgentError(f"Contenedor terminó con {proc.returncode}: {proc.stderr[-2000:]}", kind="infra")
        return parse_claude_output(proc.stdout, call)
