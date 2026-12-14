#!/usr/bin/env bash
# Ejecuta las fases del preset de calidad para el paso indicado (dev | main). Fichero de la FÁBRICA:
# se reescribe en cada arranque de producto; el QE escribe sus scripts en qa/phases/<stack>/F<n>.sh.
# Cada fase escribe metrics/*.json. Si falta un script obligatorio, falla (sin evidencia no hay éxito).
set -euo pipefail
stage="${1:?uso: qa/run-phases.sh dev|main}"
ref="${GITHUB_HEAD_REF:-${GITHUB_REF_NAME:-$(git rev-parse --abbrev-ref HEAD)}}"
export STAGE="$stage" ITEM="${ref#feature/}"
# SIZE-1 (0.68.0): duración de las pruebas de rendimiento según el tamaño del producto (qa/size.json).
if [[ -f qa/sizes.json ]]; then
  eval "$(python3 -I - <<'PY'
import json, os
table = json.load(open("qa/sizes.json"))
size = json.load(open("qa/size.json"))["size"] if os.path.exists("qa/size.json") else table["default"]
for k, v in table["sizes"][size].items():
    print(f"export {k}={v}")
print(f"export QA_SIZE={size}")
PY
)"
  echo "Tamaño del producto: ${QA_SIZE} (resistencia ${QA_SOAK_DURATION})"
fi
mkdir -p metrics
stacks=$(python3 -c 'import json;print(" ".join(json.load(open("qa/stack.json"))["stacks"]))')
for stack in $stacks; do
  for phase in F1 F2 F3 F4 F5 F6 F7 F8; do
    if [[ "$phase" == F6 && "$stage" == dev && "${QA_PERF_AT_RELEASE:-}" == 1 ]]; then
      echo "F6 (rendimiento): se mide al pasar la historia completa a pro (REL-2)"; continue
    fi
    script="qa/phases/${stack}/${phase}.sh"
    if [[ ! -f "$script" ]]; then
      echo "::error::Falta ${script}: el QE debe aplicar el preset de ${stack}"; exit 1
    fi
    echo "::group::${stack} ${phase} (${stage})"
    bash "$script"
    echo "::endgroup::"
  done
done
# Lo que mide la fábrica (negocio e integridad), firmado por el orquestador en la rama.
if [[ "$ITEM" == "dev" ]]; then
  # Release (dev -> main): la evidencia de TODOS los items de dev; de cada métrica, el peor valor.
  python3 - <<'PY'
import glob, json
plan = json.load(open("qa/gates.json"))
direction = {g["name"]: g["direction"] for g in plan["gates"]}
worst = {}
for path in sorted(glob.glob("qa/evidence/*.json")):
    for k, v in json.load(open(path)).items():
        if k not in worst:
            worst[k] = v
        else:
            worst[k] = min(worst[k], v) if direction.get(k, "min") == "min" else max(worst[k], v)
json.dump(worst, open("metrics/factory-evidence.json", "w"), indent=2)
PY
elif [[ -f "qa/evidence/${ITEM}.json" ]]; then
  cp "qa/evidence/${ITEM}.json" "metrics/factory-evidence.json"
fi
# Lo que ya han medido las fases manda sobre la evidencia de la fábrica (0.42.8): una medida de
# respaldo (p. ej. perf_regression_ratio sin referencia) no puede chocar con la medida real.
if [[ -f metrics/factory-evidence.json ]]; then
  python3 - <<'PY'
import glob, json
path = "metrics/factory-evidence.json"
measured = set()
for other in glob.glob("metrics/*.json"):
    if other != path:
        measured |= set(json.load(open(other)))
evidence = {k: v for k, v in json.load(open(path)).items() if k not in measured}
json.dump(evidence, open(path, "w"), indent=2)
PY
fi
