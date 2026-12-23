#!/bin/sh
# Explicit --name/--expected-id required; LR_HOME is never a deletion target.
set -eu
REPO_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
exec "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/demo_workspace.py" reset "$@"
