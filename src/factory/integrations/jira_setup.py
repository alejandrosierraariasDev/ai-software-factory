"""Prepara el proyecto de Jira para el tablero de la fábrica (una vez por proyecto; se puede repetir).

- Crea los estados que faltan (Análisis, Revisión QE, Arquitectura, Desarrollo, Verificación, Release,
  Entrega, Bloqueada) y los añade al flujo del proyecto con transiciones globales: desde cualquier estado
  se llega a cualquiera con una sola llamada.
- Crea el campo «Agente» (texto) y lo pone en las pantallas del proyecto.

Lo usa `factory jira preparar`. Cada paso mira antes si ya está hecho.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from factory.control_plane.board import AGENT_FIELD, NEW_STATES

Call = Callable[[str, str, dict[str, Any] | None], Any]


def _statuses_by_name(call: Call) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    start = 0
    while True:
        page = call("GET", f"/statuses/search?startAt={start}&maxResults=200", None)
        for s in page.get("values", []):
            found.setdefault(s["name"].lower(), s)
        if page.get("isLast", True) or not page.get("values"):
            return found
        start += len(page["values"])


def ensure_statuses(call: Call, log: Callable[[str], None] = print) -> dict[str, str]:
    """Nombre → id de cada estado del tablero, creando los que falten (globales)."""
    have = _statuses_by_name(call)
    missing = [(n, cat) for n, cat in NEW_STATES if n.lower() not in have]
    if missing:
        call("POST", "/statuses", {
            "scope": {"type": "GLOBAL"},
            "statuses": [{"name": n, "statusCategory": cat, "description": "Tablero de la fábrica"}
                         for n, cat in missing],
        })  # fmt: skip
        log(f"estados creados: {', '.join(n for n, _ in missing)}")
        have = _statuses_by_name(call)
    return {n: str(have[n.lower()]["id"]) for n, _ in NEW_STATES}


def _category(status: dict[str, Any]) -> str:
    cat = status.get("statusCategory")
    return str(cat.get("key") if isinstance(cat, dict) else cat).upper().replace("NEW", "TODO")


def ensure_todo(call: Call) -> dict[str, Any]:
    """Crea el estado global «Por hacer» si no existe ninguno de esa categoría."""
    new = {"name": "Por hacer", "statusCategory": "TODO", "description": "Tablero de la fábrica"}
    call("POST", "/statuses", {"scope": {"type": "GLOBAL"}, "statuses": [new]})
    return _statuses_by_name(call)["por hacer"]


def _workflow_name(call: Call, project: str) -> str:
    pid = call("GET", f"/project/{project}", None)["id"]
    schemes = call("GET", f"/workflowscheme/project?projectId={pid}", None)["values"]
    return str(schemes[0]["workflowScheme"]["defaultWorkflow"])


def ensure_workflow(
    call: Call, project: str, ids: dict[str, str], log: Callable[[str], None] = print
) -> None:
    """Añade los estados al flujo del proyecto y una transición global hacia cada estado (también hacia
    «Por hacer» y «Finalizada»), para que la fábrica mueva cualquier historia con una llamada."""
    name = _workflow_name(call, project)
    got = call("POST", "/workflows", {"workflowNames": [name]})
    wf = got["workflows"][0]
    statuses = {s["statusReference"]: s for s in wf["statuses"]}
    defs = {s["id"]: s for s in got.get("statuses", [])}
    changed = False
    todo = next((s["id"] for s in defs.values() if s["statusCategory"] == "TODO"), None)
    if todo is None:  # alguien quitó «Por hacer» del flujo: se recupera el estado global de esa categoría
        found = [s for s in _statuses_by_name(call).values() if _category(s) == "TODO"]
        found.sort(
            key=lambda s: (s["name"].lower() not in ("to do", "tareas por hacer", "por hacer"), s["id"])
        )
        if not found:
            ids_new = ensure_todo(call)
            found = [ids_new]
        pick = found[0]
        todo = str(pick["id"])
        defs[todo] = {"id": todo, "statusReference": todo, "name": pick["name"], "statusCategory": "TODO",
                      "scope": {"type": "GLOBAL"}}  # fmt: skip
        statuses[todo] = {"statusReference": todo, "layout": {"x": 0.0, "y": 80.0}, "properties": {},
                          "deprecated": False}  # fmt: skip
        changed = True
        log(f"flujo «{name}»: recuperado el estado «{pick['name']}» (por hacer)")
    done = next(s["id"] for s in defs.values() if s["statusCategory"] == "DONE")
    targets = [*ids.values(), todo, done]
    for n, sid in enumerate(ids.values()):
        if sid not in statuses:
            layout = {"x": 300.0 * (n % 5), "y": 500.0 + 120 * (n // 5)}
            statuses[sid] = {"statusReference": sid, "layout": layout, "properties": {}, "deprecated": False}
            changed = True
    transitions = list(wf["transitions"])
    for t in transitions:  # las historias nuevas empiezan en «Por hacer»
        if t["type"] == "INITIAL" and t["toStatusReference"] != todo:
            t["toStatusReference"] = todo
            changed = True
    globals_to = {t["toStatusReference"] for t in transitions if t["type"] == "GLOBAL"}
    used = {int(t["id"]) for t in transitions}
    done_actions: list[dict[str, Any]] = next(
        (t["actions"] for t in transitions if t["toStatusReference"] == done and t.get("actions")), []
    )
    for sid in targets:
        if sid in globals_to:
            continue
        tid = max(used | {0}) + 10
        used.add(tid)
        name_to = next((d["name"] for d in defs.values() if d["id"] == sid), None) or next(
            n for n, i in ids.items() if i == sid
        )
        transitions.append({
            "id": str(tid), "type": "GLOBAL", "toStatusReference": sid, "links": [],
            "name": f"→ {name_to}"[:60], "description": "Tablero de la fábrica",
            "actions": [{k: v for k, v in a.items() if k != "id"} for a in done_actions]
            if sid == done
            else [],
            "validators": [], "triggers": [], "properties": {},
        })  # fmt: skip
        changed = True
    if not changed:
        log(f"flujo «{name}»: ya estaba preparado")
        return
    all_defs = {**defs}
    categories = dict(NEW_STATES)
    for state_name, state_id in ids.items():
        all_defs.setdefault(
            state_id,
            {
                "id": state_id,
                "statusReference": state_id,
                "name": state_name,
                "statusCategory": categories[state_name],
                "scope": {"type": "GLOBAL"},
            },
        )
    body = {
        "statuses": [
            {k: d[k] for k in ("id", "statusReference", "name", "statusCategory", "description") if k in d}
            for d in all_defs.values()
        ],  # fmt: skip
        "workflows": [
            {
                "id": wf["id"],
                "version": wf["version"],
                "description": wf.get("description", ""),
                "startPointLayout": wf.get("startPointLayout"),
                "statuses": list(statuses.values()),
                "transitions": transitions,
            }
        ],  # fmt: skip
    }
    call("POST", "/workflows/update", body)
    log(f"flujo «{name}»: estados y transiciones globales añadidos")


def ensure_agent_field(call: Call, project: str, log: Callable[[str], None] = print) -> str:
    """Id del campo «Agente» (texto de una línea): se crea si no existe y se pone en las pantallas."""
    fields = call("GET", "/field", None)
    field = next((f for f in fields if f.get("custom") and f["name"] == AGENT_FIELD), None)
    if field is None:
        field = call("POST", "/field", {
            "name": AGENT_FIELD, "description": "Agente de la fábrica que tiene la historia",
            "type": "com.atlassian.jira.plugin.system.customfieldtypes:textfield",
            "searcherKey": "com.atlassian.jira.plugin.system.customfieldtypes:textsearcher",
        })  # fmt: skip
        log(f"campo «{AGENT_FIELD}» creado ({field['id']})")
    fid = str(field["id"])
    pid = call("GET", f"/project/{project}", None)["id"]
    itss = call("GET", f"/issuetypescreenscheme/project?projectId={pid}", None)["values"]
    scheme_id = itss[0]["issueTypeScreenScheme"]["id"]
    screen_schemes = {
        m["screenSchemeId"]
        for m in call("GET", f"/issuetypescreenscheme/mapping?issueTypeScreenSchemeId={scheme_id}", None)[
            "values"
        ]
    }
    screens: set[str] = set()
    for ss in screen_schemes:
        found = call("GET", f"/screenscheme?id={ss}", None)["values"]
        for s in found:
            screens |= {str(v) for v in s.get("screens", {}).values()}
    for sc in sorted(screens):
        tabs = call("GET", f"/screens/{sc}/tabs", None)
        if not tabs:
            continue
        present = {f["id"] for t in tabs for f in call("GET", f"/screens/{sc}/tabs/{t['id']}/fields", None)}
        if fid not in present:
            call("POST", f"/screens/{sc}/tabs/{tabs[0]['id']}/fields", {"fieldId": fid})
            log(f"campo «{AGENT_FIELD}» añadido a la pantalla {sc}")
    return fid


def prepare(call: Call, project: str, log: Callable[[str], None] = print) -> dict[str, Any]:
    ids = ensure_statuses(call, log)
    ensure_workflow(call, project, ids, log)
    fid = ensure_agent_field(call, project, log)
    return {"statuses": ids, "agent_field": fid}


def dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)
