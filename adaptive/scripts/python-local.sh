#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if ! command -v uv >/dev/null 2>&1 || ! uv --offline python find 3.12 >/dev/null 2>&1; then
  printf '%s\n' 'Install uv and provision local Python: uv python install 3.12' >&2
  exit 1
fi
cd "$project_root"
exec uv run --offline --no-project --python 3.12 python "$@"
