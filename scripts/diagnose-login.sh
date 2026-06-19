#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="${JELLYFIN_TUI_VENV:-$PROJECT_ROOT/.venv}"
APP="$VENV_DIR/bin/jellyfin-tui"

if [[ ! -x "$APP" ]]; then
  printf '[jellyfin-tui diagnose] app is not installed at %s. Run scripts/install.sh first.\n' "$APP" >&2
  exit 1
fi

exec "$APP" --diagnose-login
