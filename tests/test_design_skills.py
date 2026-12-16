"""0.91.0 (DESIGN-1): habilidades de diseño para quien programa y guía de diseño de la petición."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from factory.agents.roles import ROLES
from factory.agents.runner import SKILLED_ROLES, SKILLS_DIR, DockerClaudeRunner
from factory.integrations.jira import is_design_guide

SKILLS = sorted(p.parent for p in SKILLS_DIR.glob("*/SKILL.md"))
# Lo que una habilidad no puede pedir: ejecutar código bajado de internet o instalar paquetes
FORBIDDEN = re.compile(r"npx |pnpx |curl [^`\n]*\| *(ba)?sh|wget |pip install|npm (i|install) |brew install")


def test_there_are_design_skills_and_each_is_documented_with_its_license() -> None:
    readme = (SKILLS_DIR / "README.md").read_text(encoding="utf-8")
    assert len(SKILLS) >= 5 and list((SKILLS_DIR / "LICENCIAS").glob("*.txt"))
    for skill in SKILLS:
        assert f"| {skill.name} |" in readme, f"{skill.name} no está en el README con su origen y licencia"


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_every_skill_is_well_formed_and_runs_nothing_from_the_internet(skill: Path) -> None:
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    head = text.split("---")[1]
    assert re.search(r"^name:\s*\S", head, re.M) and re.search(r"^description:\s*\S", head, re.M)
    for f in skill.rglob("*"):
        if f.is_file():
            assert not FORBIDDEN.search(f.read_text(encoding="utf-8")), f"{f} pide ejecutar o instalar algo"


def _call(role: str):  # type: ignore[no-untyped-def]
    from factory.agents.runner import AgentCall

    r = ROLES[role]
    return AgentCall(role=r.name, model="m", prompt="p", output_model=r.output_model,
                     allowed_tools=r.allowed_tools)  # fmt: skip


def test_whoever_writes_the_ui_gets_the_skills_read_only_and_the_rest_do_not() -> None:
    mount = f"{SKILLS_DIR}:/home/agent/.claude/skills:ro"
    for role in ROLES:
        cmd = DockerClaudeRunner().docker_command(_call(role))
        assert (mount in cmd) == (role in SKILLED_ROLES), role
    for role in SKILLED_ROLES:
        assert "Skill" in ROLES[role].allowed_tools and "ui_design.md" in ROLES[role].extra_prompts


def test_only_the_design_guide_attachment_counts_as_a_guide() -> None:
    assert is_design_guide("jira://FACT-30/adjunto/guia-diseno.md")
    assert is_design_guide("jira://FACT-30/adjunto/Guia-Diseno-portada.md")
    assert not is_design_guide("jira://FACT-30/adjunto/reunion.md")
    assert not is_design_guide("jira://FACT-30")
