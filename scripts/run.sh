#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="${JELLYTERM_VENV:-${JELLYFIN_TUI_VENV:-$PROJECT_ROOT/.venv}}"
APP="$VENV_DIR/bin/jellyterm"

fail() {
  printf '[jellyterm run] error: %s\n' "$*" >&2
  exit 1
}

warn() {
  printf '[jellyterm run] warning: %s\n' "$*" >&2
}

have() {
  command -v "$1" >/dev/null 2>&1
}

backend_commands() {
  printf '%s\n' mpv
  printf '%s\n' vlc
  case "$(uname -s)" in
    Darwin) printf '%s\n' open ;;
    Linux) printf '%s\n' xdg-open ;;
  esac
  printf '%s\n' gst-play-1.0 ffplay
}

usage() {
  cat <<'EOF'
Usage: scripts/run.sh [jellyterm options]

Runs the jellyterm executable installed into the local virtual environment.
Run scripts/install.sh first.

Environment:
  JELLYTERM_VENV          Override the venv path. Default: ./.venv
  JELLYTERM_ALLOW_ROOT=1  Allow running as root. Not recommended.
  Legacy JELLYFIN_TUI_VENV is still honored when JELLYTERM_VENV is unset.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  if [[ -x "$APP" ]]; then
    printf '\nApplication options:\n'
    "$APP" --help
  fi
  exit 0
fi

ALLOW_ROOT="${JELLYTERM_ALLOW_ROOT:-${JELLYFIN_TUI_ALLOW_ROOT:-0}}"
if [[ "${EUID:-$(id -u)}" -eq 0 && "$ALLOW_ROOT" != "1" ]]; then
  fail "refusing to run as root. Run as your normal desktop user so config and player processes stay user-owned."
fi

[[ -x "$APP" ]] || fail "app is not installed at $APP. Run scripts/install.sh first."

if [[ ! -t 0 || ! -t 1 ]]; then
  fail "jellyterm needs an interactive terminal."
fi

if [[ -z "${TERM:-}" || "${TERM:-}" == "dumb" ]]; then
  fail "TERM is not set to an interactive terminal type."
fi

player_found=0
while IFS= read -r command; do
  if have "$command"; then
    player_found=1
    break
  fi
done < <(backend_commands)

if [[ "$player_found" -eq 0 ]]; then
  warn "no supported media backend found. Playback will not work until you install mpv, vlc, gst-play-1.0, ffplay, or xdg-open."
fi

exec "$APP" "$@"
