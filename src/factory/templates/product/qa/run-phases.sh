#!/usr/bin/env bash
# Ejecuta las fases del preset de calidad para el paso indicado (dev | main).
# Cada fase escribe metrics/<fase>.json. Si falta un script obligatorio, falla (sin evidencia no hay éxito).
set -euo pipefail
stage="${1:?uso: qa/run-phases.sh dev|main}"
mkdir -p metrics
stacks=$(python3 -c 'import json;print(" ".join(json.load(open("qa/stack.json"))["stacks"]))')
phases_dev="F1 F2 F3 F4 F5 F6 F7 F8"
for stack in $stacks; do
  for phase in $phases_dev; do
    script="qa/phases/${stack}/${phase}.sh"
    if [[ ! -x "$script" ]]; then
      echo "::error::Falta ${script}: el QE debe aplicar el preset de ${stack}"; exit 1
    fi
    STAGE="$stage" "$script"
  done
done
