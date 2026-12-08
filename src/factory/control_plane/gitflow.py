"""Política de ramas (gitflow) que aplica el orquestador.

- `feature/<item>`: donde trabajan los agentes (local).
- `dev`: preproducción.  `main`: producción.  `hotfix/<item>`: arreglos urgentes, entran por `dev`.
Decisiones: los merges los hace el orquestador por reglas; en dev y main no hay push directo,
force-push ni borrado; no se mergea sin CI verde; un hotfix nunca va directo a main.
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Literal

from factory.control_plane.rules import Decision

PROTECTED = ("dev", "main")
Actor = Literal["agent", "orchestrator", "human"]

# (origen, destino) permitidos y qué debe cumplirse
MERGE_PATHS: dict[tuple[str, str], str] = {
    ("feature/*", "dev"): "merge_gate",  # QE y reglas coinciden + CI verde
    ("hotfix/*", "dev"): "merge_gate",
    ("dev", "main"): "release_gate",  # QE de release + CI verde en dev + sin incidentes
}


@dataclass(frozen=True)
class MergeContext:
    ci_green: bool
    gate_allows: bool
    target_frozen: bool = False  # línea parada (p. ej. rendimiento empeoró)
    fixes_freeze: bool = False  # este cambio es el arreglo encargado al Architect


def merge_policy(source: str, target: str, actor: Actor, ctx: MergeContext) -> Decision:
    path = next((k for k in MERGE_PATHS if fnmatchcase(source, k[0]) and target == k[1]), None)
    if path is None:
        return Decision("deny", "reject", "GIT-1", (f"Ruta de merge no permitida: {source} → {target}",))
    if actor != "orchestrator":
        return Decision(
            "deny", "reject", "GIT-2", ("Solo el orquestador hace merges (una persona, vía escalado)",)
        )
    if ctx.target_frozen and not ctx.fixes_freeze:
        return Decision(
            "deny", "reject", "GIT-12", (f"{target} está congelada hasta que se arregle el problema",)
        )
    if not ctx.ci_green:
        return Decision("deny", "reject", "GIT-3", ("CI no está en verde",))
    if not ctx.gate_allows:
        return Decision("deny", "reject", "GIT-4", (f"No pasa {MERGE_PATHS[path]}",))
    return Decision("allow", "merge", "GIT-5", (MERGE_PATHS[path],))


def push_policy(branch: str, actor: Actor, *, force: bool = False, own_item: str | None = None) -> Decision:
    if branch in PROTECTED:
        return Decision("deny", "reject", "GIT-6", (f"Push directo prohibido en {branch}",))
    if force and actor == "agent":
        return Decision("deny", "reject", "GIT-7", ("Los agentes no hacen force-push",))
    if actor == "agent" and (own_item is None or branch != f"feature/{own_item}"):
        return Decision("deny", "reject", "GIT-8", ("Un agente solo escribe en la rama de su propio item",))
    return Decision("allow", "push", "GIT-9")


def delete_policy(branch: str) -> Decision:
    if branch in PROTECTED:
        return Decision("deny", "reject", "GIT-10", (f"{branch} no se puede borrar",))
    return Decision("allow", "delete", "GIT-11")
