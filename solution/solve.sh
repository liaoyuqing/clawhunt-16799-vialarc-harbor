#!/usr/bin/env bash
# Apply the reference implementation and rebuild the escript.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd /app
git apply --whitespace=nowarn "$SCRIPT_DIR/reference.patch"
MIX_ENV=prod mix escript.build
echo "SOLVE_OK"
