"""Configuración de la fábrica: variables de entorno, con un `.env` opcional (nunca versionado)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

RunnerKind = Literal["docker", "local", "fake"]


def load_dotenv(path: Path) -> dict[str, str]:
    """Lector mínimo de `.env` (CLAVE=valor). No pisa variables ya definidas en el entorno."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


@dataclass(frozen=True)
class Settings:
    home: Path
    db_path: Path
    runner: RunnerKind
    agent_image: str
    qe_image: str
    claude_bin: str
    github_owner: str
    jira_site: str
    jira_project: str
    jira_email: str
    jira_api_token: str

    @classmethod
    def load(cls, env_file: Path | None = Path(".env")) -> Settings:
        env = {**(load_dotenv(env_file) if env_file else {}), **os.environ}

        def get(key: str, default: str = "") -> str:
            return env.get(key, default)

        home = Path(get("FACTORY_HOME", str(Path.home() / ".factory"))).expanduser()
        runner = get("FACTORY_RUNNER", "docker")
        if runner not in ("docker", "local", "fake"):
            raise ValueError(f"FACTORY_RUNNER no válido: {runner}")
        return cls(
            home=home,
            db_path=Path(get("FACTORY_DB", str(home / "factory.db"))).expanduser(),
            runner=runner,  # type: ignore[arg-type]
            agent_image=get("FACTORY_AGENT_IMAGE", "factory-agent:latest"),
            qe_image=get("FACTORY_QE_IMAGE", "factory-qe-kit:latest"),
            claude_bin=get("CLAUDE_BIN", "claude"),
            github_owner=get("GITHUB_OWNER"),
            jira_site=get("JIRA_SITE"),
            jira_project=get("JIRA_PROJECT"),
            jira_email=get("JIRA_EMAIL"),
            jira_api_token=get("JIRA_API_TOKEN"),
        )

    def jira_ready(self) -> bool:
        return bool(self.jira_site and self.jira_email and self.jira_api_token)

    def missing(self) -> list[str]:
        """Qué falta para trabajar contra GitHub y Jira (la fábrica funciona en local sin ello)."""
        gaps = []
        if not self.github_owner:
            gaps.append("GITHUB_OWNER")
        if not self.jira_ready():
            gaps.append("JIRA_SITE / JIRA_EMAIL / JIRA_API_TOKEN")
        return gaps
