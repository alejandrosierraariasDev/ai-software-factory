"""AgentRunner: la única puerta por la que el orquestador invoca a un agente con IA.

- `ClaudeCodeRunner`: Claude Code en modo no interactivo (`claude -p`) con la suscripción.
- `FakeRunner`: respuestas programadas, para tests y para probar el flujo sin gastar.
Cambiar a Agent SDK con clave de API = añadir otra implementación de `AgentRunner`.

Cada llamada es una sesión NUEVA y no persistida (P2 / POL-023).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from factory.control_plane import rules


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

    @property
    def usage(self) -> dict[str, float]:
        """Gasto de la llamada (0.70.0, LEARN-1): tokens, segundos y coste, para saber dónde se va."""
        u = self.raw.get("usage") or {}
        out = {
            "tokens_in": u.get("input_tokens"),
            "tokens_cache": (u.get("cache_read_input_tokens") or 0)
            + (u.get("cache_creation_input_tokens") or 0)
            if u
            else None,
            "tokens_out": u.get("output_tokens"),
            "seconds": round(self.raw["duration_ms"] / 1000, 1) if self.raw.get("duration_ms") else None,
            "cost_usd": self.cost_usd,
        }
        return {k: v for k, v in out.items() if v is not None}


class AgentError(RuntimeError):
    """Fallo de infraestructura o salida no válida (lo trata el Exception Handler)."""

    def __init__(self, message: str, *, kind: str, timed_out: bool = False) -> None:
        super().__init__(message)
        self.kind = kind  # "infra" | "invalid_output"
        self.timed_out = timed_out  # TIME-1 (0.104.0): agotó su tiempo; no se repite más de una vez


class UsageLimitReached(Exception):  # noqa: N818 - no es un fallo del agente: es una pausa
    """Se ha agotado el cupo de la suscripción de Claude. NO es un error del agente ni de la fábrica:
    se para todo tal como está y se sigue sola cuando el cupo se renueva."""

    def __init__(self, detail: str, resets_at: float | None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.resets_at = resets_at  # segundos desde 1970 (UTC); None si Claude Code no dice la hora


class TimeBudgetReached(UsageLimitReached):
    """TIME-1 (0.73.0): a la vuelta no le queda tiempo para otra llamada a un agente antes de que GitHub la
    corte. Se para como con el cupo, con todo guardado, y la siguiente vuelta sigue en ese paso. Antes,
    el corte a los 330 min llegaba a mitad de una llamada y el item volvía a empezar por el análisis."""

    def __init__(self) -> None:
        import time

        super().__init__("se acaba el tiempo de esta vuelta", time.time())


class DeadlineRunner:
    """Envuelve un runner: no empieza una llamada que no acabaría antes de `deadline` (segundos, reloj del
    sistema) aunque tardase todo su tiempo máximo."""

    def __init__(self, inner: AgentRunner, deadline: float, clock: Callable[[], float] | None = None) -> None:
        import time

        self.inner, self.deadline, self.clock = inner, deadline, clock or time.time

    def run(self, call: AgentCall) -> AgentResult:
        if self.clock() + call.timeout_s > self.deadline:
            raise TimeBudgetReached()
        return self.inner.run(call)


_LIMIT = re.compile(
    r"usage limit reached|hit your (?:[\w-]+ )?limit"  # 0.50.0: también «hit your 5-hour limit»
    r"|(?:opus|sonnet|session|weekly) limit|out of usage",
    re.I,
)
_EPOCH = re.compile(r"\|\s*(\d{10})\b")
_RESETS = re.compile(
    r"resets\s+(?:at\s+)?(?:(?P<mon>[A-Z][a-z]{2})\w*\s+(?P<day>\d{1,2}),?\s+(?:at\s+)?)?"
    r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>am|pm)?(?:\s*\((?P<tz>[\w/+-]+)\))?",
    re.I,
)
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}  # noqa: SIM905


def detect_limit(text: str, now: float | None = None) -> UsageLimitReached | None:
    """Reconoce el aviso de cupo agotado de Claude Code y, si lo dice, a qué hora se renueva."""
    import time
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if not text or not _LIMIT.search(text):
        return None
    now = time.time() if now is None else now
    detail = text.strip().splitlines()[-1][:300] if text.strip() else "límite de uso"
    if m := _EPOCH.search(text):
        return UsageLimitReached(detail, float(m.group(1)))
    m = _RESETS.search(text)
    if not m:
        return UsageLimitReached(detail, None)
    try:
        tz = ZoneInfo(m.group("tz") or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    hour, minute = int(m.group("h")), int(m.group("m") or 0)
    ap = (m.group("ap") or "").lower()
    if ap == "pm" and hour < 12:
        hour += 12
    if ap == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return UsageLimitReached(detail, None)
    local_now = datetime.fromtimestamp(now, tz)
    if m.group("mon") and m.group("mon").lower()[:3] in _MONTHS:
        month, day = _MONTHS[m.group("mon").lower()[:3]], int(m.group("day"))
        try:
            when = local_now.replace(month=month, day=day, hour=hour, minute=minute, second=0, microsecond=0)
        except ValueError:
            return UsageLimitReached(detail, None)
        if when < local_now - timedelta(days=1):
            when = when.replace(year=when.year + 1)
    else:
        when = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if when <= local_now:
            when += timedelta(days=1)
    return UsageLimitReached(detail, when.timestamp())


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
        if settings := self.settings(call):
            cmd += ["--settings", json.dumps(settings)]
        return cmd

    def settings(self, call: AgentCall) -> dict[str, Any] | None:
        """Ajustes de Claude Code para esta llamada: el guardián de escrituras si el rol escribe."""
        return self.guard_settings(call.write_allowed_paths) if call.write_allowed_paths else None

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
                    },
                    {  # SLOW-1 (0.115.0): ni la mutación ni las fases de calidad caben en 30 min
                        "matcher": "Bash",
                        "hooks": [
                            {
                                "type": "command",
                                "command": f"{self.python} -m factory.agents.guard --commands",
                            }
                        ],
                    },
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
                errors="replace",
                cwd=call.cwd,
                timeout=call.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AgentError(timeout_text(call), kind="infra", timed_out=True) from exc
        except OSError as exc:
            raise AgentError(f"No se pudo ejecutar Claude Code: {exc}", kind="infra") from exc
        if proc.returncode != 0:
            if limit := detect_limit(f"{proc.stdout}\n{proc.stderr}"):
                raise limit
            raise AgentError(f"claude -p terminó con {proc.returncode}: {proc.stderr[-2000:]}", kind="infra")
        return parse_claude_output(proc.stdout, call)


CRASH_CODE = 139  # el cliente de Claude Code se cae (SIGSEGV) sin dejar mensaje
CRASH_FALLBACK = {rules.FABLE: "claude-opus-5-5"}  # CRASH-1: modelo con el que se repite


def timeout_text(call: AgentCall) -> str:
    return f"El agente {call.role} no respondió en {call.timeout_s // 60} min"


def container_name(call: AgentCall) -> str:
    return f"factory-{call.role}-{call.session_id}"


# TOP-1 (0.110.0): `docker top` exige la columna PID («Couldn't find PID field in ps output»). Con solo
# «etime,args» fallaba siempre y ni un corte por tiempo ni una caída decía qué seguía en marcha (FACT-54).
TOP_FIELDS = ("-o", "pid,etime,args")


MAX_COMMAND_CHARS = 160  # TOP-2 (0.113.0): por proceso, el FINAL de la orden


def running_lines(top_stdout: str) -> str:
    """«tiempo …final de la orden» de cada proceso, sin la cabecera ni el PID. TOP-2 (0.113.0): Claude Code
    envuelve cada orden en un preámbulo de shell de miles de caracteres y la orden real va al final; en
    FACT-57 la pista guardada era solo ese preámbulo."""
    out = []
    for line in top_stdout.splitlines()[1:]:
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        cmd = " ".join(parts[2].split())
        if len(cmd) > MAX_COMMAND_CHARS:
            cmd = "…" + cmd[-MAX_COMMAND_CHARS:]
        out.append(f"{parts[1]} {cmd}")
    return " | ".join(out)


def exit_reason(stdout: str, stderr: str) -> str:
    """Por qué falló el agente: Claude Code deja el motivo en el JSON de stdout, no en stderr (FACT-2)."""
    parts = [stderr.strip()[-2000:]] if stderr.strip() else []
    try:
        raw = json.loads(stdout)
    except (json.JSONDecodeError, TypeError):
        raw = None
    if isinstance(raw, dict):
        keys = ("subtype", "api_error_status", "result", "errors")
        parts += [f"{k}={raw[k]}"[:1000] for k in keys if raw.get(k) not in (None, "", [])]
    elif stdout.strip():
        parts.append(stdout.strip()[-2000:])
    return "; ".join(parts) or "sin mensaje del agente"


def parse_claude_output(stdout: str, call: AgentCall) -> AgentResult:
    try:
        raw = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise AgentError(f"La salida de Claude Code no es JSON: {exc}", kind="invalid_output") from exc
    if raw.get("is_error"):
        if limit := detect_limit(str(raw.get("result", ""))):
            raise limit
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


# DESIGN-1 (0.91.0): quien programa algo que se ve tiene habilidades de diseño revisadas (ver su README)
SKILLS_DIR = Path(__file__).parent / "skills"
SKILLED_ROLES = frozenset({"developer", "architect_fix"})
HEARTBEAT = "/tmp/.factory-alive"  # HANG-2: se toca cada vez que el agente usa una herramienta


def crash_clues(seen: dict[str, str]) -> str:
    """CRASH-3 (0.100.0): lo último que vio el vigilante antes de que el contenedor se cayera."""
    parts = []
    if running := seen.get("running"):
        parts.append(f"en marcha: {running}")
    if disk := seen.get("disk"):
        parts.append(f"disco temporal: {disk}")
    return "; ".join(parts)


IDLE_LIMIT_S = 15 * 60  # sin usar ninguna herramienta en este tiempo, el agente está colgado
WATCH_EVERY_S = 60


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
        self.idle_limit_s, self.watch_every_s = float(IDLE_LIMIT_S), float(WATCH_EVERY_S)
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
            "--init",  # CRASH-3 (0.100.0): un init recoge los procesos hijos; el cliente no es el PID 1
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
            "--name",
            container_name(call),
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
        if call.role in SKILLED_ROLES:  # DESIGN-1 (0.91.0): habilidades de diseño, de solo lectura
            cmd += ["-v", f"{SKILLS_DIR}:/home/agent/.claude/skills:ro"]
        if call.cwd is not None:
            cmd += ["-v", f"{call.cwd}:/work:{'rw' if writable else 'ro'}", "-w", "/work"]
        return [*cmd, self.image, *self.build_command(call)]

    def settings(self, call: AgentCall) -> dict[str, Any] | None:
        """HANG-2 (0.86.0): además del guardián, un latido antes y después de cada herramienta."""
        base = super().settings(call) or {"hooks": {}}
        beat = {"matcher": "*", "hooks": [{"type": "command", "command": f"touch {HEARTBEAT}"}]}
        for event in ("PreToolUse", "PostToolUse"):
            base["hooks"][event] = [*base["hooks"].get(event, []), beat]
        return base

    def _docker_out(self, *args: str) -> str:
        res = subprocess.run([self.docker, *args], capture_output=True, text=True, errors="replace",
                             check=False, timeout=60)  # fmt: skip
        return res.stdout.strip() if res.returncode == 0 else ""

    def _running(self, call: AgentCall) -> str:
        return running_lines(self._docker_out("top", container_name(call), *TOP_FIELDS))[-1500:]

    def _watch(self, call: AgentCall, stop: threading.Event, seen: dict[str, str]) -> None:
        """HANG-2 (0.86.0): en FACT-23 y FACT-24 el agente pasó 60 min sin responder y se esperó la hora
        entera. Si en `idle_limit_s` no usa ninguna herramienta, se corta y se dice qué seguía en marcha.
        De paso se apunta la memoria que usa, para saber por qué se cae cuando se cae (CRASH-2)."""
        started, name = time.monotonic(), container_name(call)
        while not stop.wait(self.watch_every_s):
            if mem := self._docker_out("stats", "--no-stream", "--format", "{{.MemUsage}}", name):
                seen["memory"] = mem
            # CRASH-3 (0.100.0): FACT-40 se cayó 4 veces (139) sin mensaje. Qué corría y cuánto disco
            # temporal quedaba en la última mirada, para que la próxima caída diga por qué.
            if running := self._running(call):
                seen["running"] = running[-600:]
            if disk := self._docker_out("exec", name, "sh", "-c", "df -h /home/agent /tmp | tail -n 2"):
                seen["disk"] = " | ".join(" ".join(line.split()) for line in disk.splitlines())
            ago = self._docker_out(
                "exec", name, "sh", "-c", f"echo $(( $(date +%s) - $(stat -c %Y {HEARTBEAT}) ))"
            )
            idle = int(ago) if ago.isdigit() else time.monotonic() - started
            if idle >= self.idle_limit_s:
                running = self._running(call)
                why = (
                    f"HANG-2: el agente {call.role} lleva {int(idle) // 60} min sin usar ninguna herramienta"
                )
                seen["stalled"] = why + (f"; seguía en marcha: {running}" if running else "")
                subprocess.run([self.docker, "kill", name], capture_output=True, check=False)
                return

    def run(self, call: AgentCall) -> AgentResult:
        stop, seen = threading.Event(), dict[str, str]()
        threading.Thread(target=self._watch, args=(call, stop, seen), daemon=True).start()
        try:
            return self._run(call, seen)
        finally:
            stop.set()

    def _run(self, call: AgentCall, seen: dict[str, str]) -> AgentResult:
        try:
            proc = subprocess.run(
                self.docker_command(call),
                input=call.prompt,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=call.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            # HANG-1 (0.77.0): antes de pararlo, qué seguía en marcha (FACT-24: una hora sin pistas).
            top = subprocess.run(
                [self.docker, "top", container_name(call), *TOP_FIELDS],
                capture_output=True, text=True, errors="replace", check=False,
            )  # fmt: skip
            running = running_lines(top.stdout) if top.returncode == 0 else ""
            # Matar el cliente no para el contenedor: se para por su nombre para que no siga escribiendo.
            subprocess.run([self.docker, "kill", container_name(call)], capture_output=True, check=False)
            why = timeout_text(call) + (f"; seguía en marcha: {running[-1500:]}" if running else "")
            raise AgentError(why, kind="infra", timed_out=True) from exc
        except OSError as exc:
            raise AgentError(
                f"No se pudo ejecutar el contenedor del agente: {exc.strerror or exc}", kind="infra"
            ) from exc
        if stalled := seen.get("stalled"):
            raise AgentError(stalled, kind="infra")
        if proc.returncode != 0:
            if limit := detect_limit(f"{proc.stdout}\n{proc.stderr}"):
                raise limit
            reason = exit_reason(proc.stdout, proc.stderr)
            if mem := seen.get("memory"):  # CRASH-2 (0.86.0): con cuánta memoria se cayó
                reason += f" (memoria del contenedor: {mem}, límite {self.memory})"
            if clues := crash_clues(seen):  # CRASH-3 (0.100.0)
                reason += f"; {clues}"
            if proc.returncode == CRASH_CODE:
                print(f"CRASH-2 {call.role} con {call.model}: {reason}", file=sys.stderr)
            if proc.returncode == CRASH_CODE and (fallback := CRASH_FALLBACK.get(call.model)):
                # CRASH-1 (0.80.0): el cliente se cae (139) con este modelo; se repite con el siguiente
                # en vez de bloquear la parte (FACT-19, FACT-22 y FACT-23: siempre con Fable).
                return self.run(replace(call, model=fallback, session_id=str(uuid.uuid4())))
            raise AgentError(f"Contenedor terminó con {proc.returncode}: {reason}", kind="infra")
        return parse_claude_output(proc.stdout, call)
