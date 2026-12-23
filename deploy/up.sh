#!/usr/bin/env bash
set -euo pipefail
root_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root_dir"
config_file="${LR_DEPLOY_ENV_FILE:-.local/demo.env}"
if [[ ! -f "$config_file" ]]; then
  printf '%s\n' 'Missing local deployment configuration.' 'Copy deploy/.env.example to .local/demo.env and set the access password locally.' >&2
  exit 2
fi
docker compose version >/dev/null
docker compose --env-file /dev/null up --build --detach --wait --wait-timeout 180
printf 'Local workbench: http://127.0.0.1:%s\n' "${LR_WEB_PORT:-8000}"
