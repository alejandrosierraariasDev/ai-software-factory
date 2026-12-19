"""Roles del Execution Plane para la primera versión: modelo, herramientas e instrucciones.

Ver agents/*.md y control-plane/model-router.md. La primera versión trabaja en nivel 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources

from pydantic import BaseModel

from factory.agents import outputs

READ_ONLY_TOOLS = ("Read", "Glob", "Grep")
DEVELOPER_TOOLS = ("Read", "Glob", "Grep", "Edit", "Write", "MultiEdit", "Bash", "Skill")  # Skill: 0.91.0
NEVER = ("WebFetch", "WebSearch", "Task", "Agent")


# TIME-1 (0.104.0, decisión de la persona): ningún rol trabaja más de 30 min en una llamada. Si no le
# basta, la tarea es demasiado grande: las partes son más pequeñas (rules.MAX_CRITERIA).
MAX_CALL_S = 1800


@dataclass(frozen=True)
class Role:
    name: str
    prompt_file: str
    output_model: type[BaseModel]
    model: str
    effort: str
    allowed_tools: tuple[str, ...] = READ_ONLY_TOOLS
    disallowed_tools: tuple[str, ...] = NEVER
    timeout_s: int = MAX_CALL_S  # TIME-1 (0.104.0): ninguna llamada pasa de 30 min, tampoco las que programan
    extra_prompts: tuple[str, ...] = ()  # conocimientos añadidos (p. ej. diseño UX/UI, 0.69.0)

    def system_prompt(self) -> str:
        files = resources.files("factory.agents.prompts")
        parts = [files.joinpath(f).read_text(encoding="utf-8")
                 for f in ("_common.md", self.prompt_file, *self.extra_prompts)]  # fmt: skip
        return "\n\n".join(parts)


# 0.69.0 (UI-1): quien escribe el código de la interfaz sabe también de diseño UX/UI y frontend.
UI_DESIGN = ("ui_design.md",)


# El modelo del QE es distinto del agente que evalúa (POL-011, hipótesis que se mide).
ROLES: dict[str, Role] = {
    r.name: r
    for r in (
        Role("po", "po.md", outputs.PoOutput, "claude-sonnet-5-5", "medium"),
        Role("po_triage", "po_triage.md", outputs.TriageOutput, "claude-opus-5-5", "high"),
        Role("qe_blind", "qe_blind.md", outputs.BlindDerivationOutput, "claude-opus-5-5", "medium"),
        Role("qe_compare", "qe_compare.md", outputs.SpecComparisonOutput, "claude-opus-5-5", "medium"),
        Role("qe_strategy", "qe_strategy.md", outputs.StrategyOutput, "claude-opus-5-5", "medium"),
        Role(
            "developer",
            "developer.md",
            outputs.DeveloperOutput,
            "claude-sonnet-5-5",
            "medium",
            allowed_tools=DEVELOPER_TOOLS,
            timeout_s=MAX_CALL_S,
            extra_prompts=UI_DESIGN,
        ),
        Role("qe_verifier", "qe_verifier.md", outputs.VerifierOutput, "claude-opus-5-5", "medium"),
        Role("qe_gates", "qe_gates.md", outputs.GateProposalOutput, "claude-opus-5-5", "high"),
        Role("architect_gates", "architect_gates.md", outputs.GateProposalOutput, "claude-opus-5-5", "high"),
        Role("architect_stack", "architect_stack.md", outputs.StackDecisionOutput, "claude-opus-5-5", "high"),
        # COST-1 (0.95.0): esfuerzo medio; ayuda corta, no un diseño nuevo
        Role("architect_help", "architect_help.md", outputs.ArchitectHelpOutput, "claude-opus-5-5", "medium"),
        # 0.87.0 (TRIAGE-1): repaso corto y barato de quién tiene la culpa antes de una ronda del Arquitecto
        Role("qe_triage", "qe_triage.md", outputs.BlameOutput, "claude-sonnet-5-5", "low", timeout_s=900),
        # 0.47.0: agotado el Developer, el Arquitecto programa él mismo. COST-1 (0.95.0): con Opus y esfuerzo
        # medio (con Fable se llevaba el 47 % del coste de la fábrica). TIME-1 (0.104.0): como mucho 30 min.
        Role(
            "architect_fix",
            "architect_fix.md",
            outputs.ArchitectFixOutput,
            "claude-opus-5-5",
            "medium",
            allowed_tools=DEVELOPER_TOOLS,
            timeout_s=MAX_CALL_S,
            extra_prompts=UI_DESIGN,
        ),
        Role(
            "qe_harness",
            "qe_harness.md",
            outputs.HarnessOutput,
            "claude-opus-5-5",
            "high",
            allowed_tools=DEVELOPER_TOOLS,
            timeout_s=MAX_CALL_S,
        ),
        # 0.59.0 (DOCS-1): en el paso de la historia completa a pro, el Developer documenta el producto.
        Role(
            "developer_docs",
            "developer_docs.md",
            outputs.DeveloperOutput,
            "claude-sonnet-5-5",
            "medium",
            allowed_tools=DEVELOPER_TOOLS,
            timeout_s=MAX_CALL_S,
        ),
        # 0.68.0 (SIZE-1): tamaño del producto para dimensionar las pruebas de rendimiento.
        Role("architect_size", "architect_size.md", outputs.SizeOutput, "claude-opus-5-5", "high"),
        Role("qe_size", "qe_size.md", outputs.SizeOutput, "claude-opus-5-5", "high"),
        Role("qe_release", "qe_release.md", outputs.ReleaseVerdictOutput, "claude-opus-5-5", "high"),
        # Otro modelo distinto al del PO que escribió la spec, sin ver el código (aceptación a ciegas).
        Role("po_acceptance", "po_acceptance.md", outputs.AcceptanceOutput, "claude-opus-5-5", "medium"),
    )
}
