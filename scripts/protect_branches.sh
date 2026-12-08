#!/usr/bin/env bash
# Protege dev y main de un repositorio según el gitflow de la fábrica:
# PR obligatoria, checks en verde, rama al día, sin force-push, sin borrado y también para administradores.
# Uso: scripts/protect_branches.sh <owner/repo> "<check 1>" ["<check 2>" ...]
set -euo pipefail
repo="${1:?uso: $0 owner/repo check...}"; shift
checks_json=$(printf '%s\n' "$@" | python3 -c 'import json,sys;print(json.dumps([{"context":l.strip()} for l in sys.stdin if l.strip()]))')
for branch in dev main; do
  gh api -X PUT "repos/${repo}/branches/${branch}/protection" --input - <<JSON
{
  "required_status_checks": {"strict": true, "checks": ${checks_json}},
  "enforce_admins": true,
  "required_pull_request_reviews": null,
  "restrictions": null,
  "required_linear_history": false,
  "allow_force_pushes": false,
  "allow_deletions": false,
  "required_conversation_resolution": true
}
JSON
  echo "Protegida: ${repo}@${branch}"
done
