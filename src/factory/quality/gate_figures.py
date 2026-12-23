"""Cifras por comprobación y de quién fue cada fallo (GATE-FIG-1, 0.131.0; ideas de gdd).

Cada vez que la fábrica juzga algo deja un evento `gate_run`: qué comprobación (`gate`), con qué resultado
(`pass`/`fail`), sobre qué código (`sha`) y con qué juez (`judge`: huella de las pruebas o de la configuración
de calidad con que se juzgó). Con eso, sin preguntar a ningún agente:

- **De quién fue cada fallo** (como `attribute_failures` de gdd): cada fallo se empareja con el siguiente pase
  de la misma comprobación. Si no cambió nada (mismo código y mismo juez), fue el **entorno**; si solo cambió
  el juez, fue la **prueba**; si cambió el código, el **producto**. Sin pase posterior, queda **abierto**.
- **Cifras por comprobación**: ejecuciones, fallos por causa, si es **inestable** (pasa y falla con el mismo
  código y el mismo juez) y si es **silenciosa** (muchas ejecuciones seguidas sin cazar nada). De ahí salen
  propuestas (rebajarla a «informa», ponerla en cuarentena, endurecer las pruebas); las propuestas no cambian
  nada solas.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

CAUSES = ("producto", "prueba", "entorno", "abierto")
SILENT_RUNS = 10  # gdd `silent_runs`: ejecuciones seguidas que bloquean y no cazan nada
SENT_BACK = 3  # gdd `sent_back`: fallos que fueron de la prueba antes de pedir pruebas más fuertes


def judge_of(folder: Path) -> str:
    """Huella del juez: el contenido de las pruebas (o de la configuración) con que se juzgó."""
    if not folder.is_dir():
        return ""
    h = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(str(f.relative_to(folder)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def runs_of(events: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e["data"] for e in events if e["kind"] == "gate_run"]


def attribute(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cada fallo con su causa, en orden. `runs` en orden cronológico."""
    out = []
    for i, run in enumerate(runs):
        if run.get("result") != "fail":
            continue
        after = next(
            (r for r in runs[i + 1 :] if r["gate"] == run["gate"] and r.get("result") == "pass"), None
        )
        if after is None:
            cause = "abierto"
        elif after.get("sha") != run.get("sha"):
            cause = "producto"  # basta un cambio de código (gdd: una ruta de producto)
        elif after.get("judge") != run.get("judge"):
            cause = "prueba"
        else:
            cause = "entorno"
        out.append({"gate": run["gate"], "sha": run.get("sha"), "cause": cause})
    return out


def figures(runs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Por comprobación: ejecuciones, fallos por causa, inestable, silenciosa y propuestas."""
    causes: dict[str, Counter[str]] = {}
    for f in attribute(runs):
        causes.setdefault(f["gate"], Counter())[f["cause"]] += 1
    out: dict[str, dict[str, Any]] = {}
    for gate in dict.fromkeys(r["gate"] for r in runs):
        mine = [r for r in runs if r["gate"] == gate]
        seen: dict[tuple[str, str], set[str]] = {}
        for r in mine:
            seen.setdefault((str(r.get("sha")), str(r.get("judge"))), set()).add(str(r.get("result")))
        flaky = any({"pass", "fail"} <= results for results in seen.values())
        streak = 0
        for r in reversed(mine):
            if r.get("result") != "pass":
                break
            streak += 1
        by_cause = causes.get(gate, Counter())
        proposals = []
        if flaky:
            proposals.append("cuarentena: pasa y falla con el mismo código y las mismas pruebas")
        if streak >= SILENT_RUNS:
            proposals.append(f"rebajar a «informa»: {streak} ejecuciones seguidas sin cazar nada")
        if by_cause["prueba"] >= SENT_BACK:
            proposals.append(f"pruebas más fuertes: {by_cause['prueba']} fallos fueron de la propia prueba")
        out[gate] = {
            "ejecuciones": len(mine),
            "fallos": sum(r.get("result") == "fail" for r in mine),
            "por_causa": {c: by_cause[c] for c in CAUSES if by_cause[c]},
            "inestable": flaky,
            "propuestas": proposals,
        }
    return out


# ZONE-1 (0.135.0, idea de gdd): zonas de riesgo por carpeta. La protegida la declara la persona y nunca gana
# confianza; las demás la ganan con cambios limpios seguidos y la pierden con uno que falle.
TRUST_AFTER = 10
PROTECTED = "protegida"


def zone_of(path: str, protected: tuple[str, ...]) -> str:
    """Zona de un fichero: «protegida» si cae bajo una ruta declarada; si no, su carpeta de primer nivel."""
    if any(fnmatch(path, p) or path.startswith(p.rstrip("*").rstrip("/") + "/") for p in protected):
        return PROTECTED
    return path.split("/", 1)[0] if "/" in path else "."


def zones(changes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Estado de cada zona a partir de los cambios integrados (`zone_change`: zonas tocadas y si fue limpio).
    Un cambio limpio no necesitó ninguna corrección; uno que no lo fue devuelve la zona a «amarilla»."""
    out: dict[str, dict[str, Any]] = {}
    for c in changes:
        for z in c.get("zones", []):
            st = out.setdefault(
                z, {"cambios": 0, "limpios_seguidos": 0, "estado": "amarilla", "propuestas": []}
            )
            st["cambios"] += 1
            st["limpios_seguidos"] = st["limpios_seguidos"] + 1 if c.get("clean") else 0
    for z, st in out.items():
        if z == PROTECTED:
            st["estado"] = "roja"  # en la protegida no hay atajos, ni cuarentena ni rebajas
        elif st["limpios_seguidos"] >= TRUST_AFTER:
            st["estado"] = "verde"
            st["propuestas"].append(f"confianza: {st['limpios_seguidos']} cambios limpios seguidos")
    return out
