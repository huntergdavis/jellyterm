#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'
umask 077

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="${JELLYTERM_VENV:-${JELLYFIN_TUI_VENV:-$PROJECT_ROOT/.venv}}"

INSTALL_SYSTEM_PACKAGES=1
ASSUME_YES=0
RUN_TESTS=0
PLAYER_SET="mpv-terminal"

usage() {
  cat <<'EOF'
Usage: scripts/install.sh [options]

Creates a local virtual environment and installs jellyterm from this checkout.
It installs system prerequisites by default after a prompt.

Options:
  --skip-system-packages     Do not install OS packages; only create/update the Python venv.
  --install-system-packages  Kept for compatibility; system package install is already the default.
  --player auto|mpv-terminal|mpv|vlc|gstreamer|ffplay|system|all
                             Choose which player packages to install when OS package install is enabled.
                             Default: mpv-terminal, which installs mpv for in-terminal playback.
  --yes                      Do not prompt before installing OS packages.
  --run-tests                Run the unit test suite after install.
  -h, --help                 Show this help.

Environment:
  JELLYTERM_VENV          Override the venv path. Default: ./.venv
  JELLYTERM_ALLOW_ROOT=1  Allow running this installer as root. Not recommended.
  Legacy JELLYFIN_TUI_VENV is still honored when JELLYTERM_VENV is unset.
EOF
}

log() {
  printf '[jellyterm install] %s\n' "$*"
}

warn() {
  printf '[jellyterm install] warning: %s\n' "$*" >&2
}

fail() {
  printf '[jellyterm install] error: %s\n' "$*" >&2
  exit 1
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

system_default_video_handler() {
  [[ "$(uname -s)" == "Linux" ]] || return 0
  have xdg-mime || return 0
  local mime handler
  for mime in video/mp4 video/x-matroska video/x-msvideo video/webm application/vnd.apple.mpegurl; do
    handler="$(xdg-mime query default "$mime" 2>/dev/null || true)"
    if [[ -n "$handler" ]]; then
      printf '%s\n' "$handler"
      return 0
    fi
  done
}

confirm() {
  local prompt="$1"
  if [[ "$ASSUME_YES" -eq 1 ]]; then
    return 0
  fi
  local answer
  read -r -p "$prompt [Y/n] " answer
  case "$answer" in
    ""|y|Y|yes|YES) return 0 ;;
    *) return 1 ;;
  esac
}

run_with_sudo() {
  if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    "$@"
  elif have sudo; then
    sudo "$@"
  else
    fail "sudo is required to install system packages, or install them manually."
  fi
}

detect_package_manager() {
  if have apt-get; then
    printf 'apt\n'
  elif have dnf; then
    printf 'dnf\n'
  elif have pacman; then
    printf 'pacman\n'
  elif have zypper; then
    printf 'zypper\n'
  elif have brew; then
    printf 'brew\n'
  else
    printf 'unknown\n'
  fi
}

package_list_for() {
  local manager="$1"
  local player="$2"
  local packages=()

  case "$manager" in
    apt)
      packages=(python3 python3-venv python3-pip ca-certificates)
      case "$player" in
        auto) packages+=(mpv xdg-utils) ;;
        mpv-terminal) packages+=(mpv) ;;
        mpv) packages+=(mpv) ;;
        vlc) packages+=(vlc) ;;
        gstreamer) packages+=(gstreamer1.0-tools) ;;
        ffplay) packages+=(ffmpeg) ;;
        system) packages+=(xdg-utils) ;;
        all) packages+=(mpv vlc gstreamer1.0-tools ffmpeg xdg-utils) ;;
      esac
      ;;
    dnf)
      packages=(python3 python3-pip ca-certificates)
      case "$player" in
        auto) packages+=(mpv xdg-utils) ;;
        mpv-terminal) packages+=(mpv) ;;
        mpv) packages+=(mpv) ;;
        vlc) packages+=(vlc) ;;
        gstreamer) packages+=(gstreamer1-plugins-base-tools) ;;
        ffplay) packages+=(ffmpeg) ;;
        system) packages+=(xdg-utils) ;;
        all) packages+=(mpv vlc gstreamer1-plugins-base-tools ffmpeg xdg-utils) ;;
      esac
      ;;
    pacman)
      packages=(python python-pip ca-certificates)
      case "$player" in
        auto) packages+=(mpv xdg-utils) ;;
        mpv-terminal) packages+=(mpv) ;;
        mpv) packages+=(mpv) ;;
        vlc) packages+=(vlc) ;;
        gstreamer) packages+=(gst-plugins-base) ;;
        ffplay) packages+=(ffmpeg) ;;
        system) packages+=(xdg-utils) ;;
        all) packages+=(mpv vlc gst-plugins-base ffmpeg xdg-utils) ;;
      esac
      ;;
    zypper)
      packages=(python3 python3-pip python3-venv ca-certificates)
      case "$player" in
        auto) packages+=(mpv xdg-utils) ;;
        mpv-terminal) packages+=(mpv) ;;
        mpv) packages+=(mpv) ;;
        vlc) packages+=(vlc) ;;
        gstreamer) packages+=(gstreamer-utils) ;;
        ffplay) packages+=(ffmpeg) ;;
        system) packages+=(xdg-utils) ;;
        all) packages+=(mpv vlc gstreamer-utils ffmpeg xdg-utils) ;;
      esac
      ;;
    brew)
      packages=(python)
      case "$player" in
        auto) packages+=(mpv) ;;
        mpv-terminal) packages+=(mpv) ;;
        mpv) packages+=(mpv) ;;
        vlc) packages+=(vlc) ;;
        gstreamer) packages+=(gstreamer) ;;
        ffplay) packages+=(ffmpeg) ;;
        system) ;;
        all) packages+=(mpv vlc gstreamer ffmpeg) ;;
      esac
      ;;
  esac

  printf '%s\n' "${packages[@]}"
}

install_system_packages() {
  local manager="$1"
  [[ "$manager" != "unknown" ]] || fail "could not detect a supported package manager."

  local packages=()
  local package
  while IFS= read -r package; do
    [[ -n "$package" ]] && packages+=("$package")
  done < <(package_list_for "$manager" "$PLAYER_SET")
  [[ "${#packages[@]}" -gt 0 ]] || return 0

  log "Package manager: $manager"
  log "Packages: ${packages[*]}"
  confirm "Install these system packages now?" || {
    warn "skipping OS package install."
    return 0
  }

  case "$manager" in
    apt)
      run_with_sudo apt-get update
      run_with_sudo apt-get install -y "${packages[@]}"
      ;;
    dnf)
      run_with_sudo dnf install -y "${packages[@]}"
      ;;
    pacman)
      run_with_sudo pacman -Syu --needed --noconfirm "${packages[@]}"
      ;;
    zypper)
      run_with_sudo zypper install -y "${packages[@]}"
      ;;
    brew)
      brew install "${packages[@]}"
      ;;
  esac
}

check_python() {
  have python3 || fail "python3 is missing. Install Python 3.11+ manually or re-run without --skip-system-packages."
  python3 - <<'PY' || fail "Python 3.11 or newer is required."
import sys
raise SystemExit(0 if sys.version_info >= (3, 11) else 1)
PY
}

check_venv_module() {
  python3 -m venv --help >/dev/null 2>&1 || {
    fail "python3 venv support is missing. On Debian/Ubuntu install python3-venv."
  }
}

create_or_update_venv() {
  log "Creating/updating venv at $VENV_DIR"
  python3 -m venv "$VENV_DIR"
  "$VENV_DIR/bin/python" -m pip install --upgrade pip setuptools
  "$VENV_DIR/bin/python" -m pip uninstall -y jellyfin-tui >/dev/null 2>&1 || true
  "$VENV_DIR/bin/python" -m pip install -e "$PROJECT_ROOT"
}

smoke_test() {
  log "Running CLI smoke test"
  "$VENV_DIR/bin/jellyterm" --help >/dev/null
  if [[ "$RUN_TESTS" -eq 1 ]]; then
    log "Running unit tests"
    PYTHONPATH="$PROJECT_ROOT/src" "$VENV_DIR/bin/python" -m unittest discover -s "$PROJECT_ROOT/tests"
  fi
}

report_players() {
  log "Playback backend check:"
  local system_handler
  system_handler="$(system_default_video_handler)"
  if [[ -n "$system_handler" ]]; then
    printf '  system default video handler: %s\n' "$system_handler"
  fi
  local found=0
  while IFS= read -r command; do
    if have "$command"; then
      printf '  ok      %s -> %s\n' "$command" "$(command -v "$command")"
      found=1
    else
      printf '  missing %s\n' "$command"
    fi
  done < <(backend_commands)
  if [[ "$found" -eq 0 ]]; then
    warn "no supported playback backend found. Install mpv, vlc, gst-play-1.0, ffplay, or xdg-open."
  fi
}

while [[ "$#" -gt 0 ]]; do
  case "$1" in
    --install-system-packages) INSTALL_SYSTEM_PACKAGES=1 ;;
    --skip-system-packages) INSTALL_SYSTEM_PACKAGES=0 ;;
    --yes) ASSUME_YES=1 ;;
    --run-tests) RUN_TESTS=1 ;;
    --player)
      shift
      [[ "$#" -gt 0 ]] || fail "--player requires a value."
      PLAYER_SET="$1"
      case "$PLAYER_SET" in
        auto|mpv-terminal|mpv|vlc|gstreamer|ffplay|system|all) ;;
        *) fail "unsupported player package set: $PLAYER_SET" ;;
      esac
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      fail "unknown argument: $1"
      ;;
  esac
  shift
done

ALLOW_ROOT="${JELLYTERM_ALLOW_ROOT:-${JELLYFIN_TUI_ALLOW_ROOT:-0}}"
if [[ "${EUID:-$(id -u)}" -eq 0 && "$ALLOW_ROOT" != "1" ]]; then
  fail "do not run this installer as root. Use your normal user; the script will ask for sudo only for OS packages."
fi

[[ -f "$PROJECT_ROOT/pyproject.toml" ]] || fail "could not find pyproject.toml in $PROJECT_ROOT."

if [[ "$INSTALL_SYSTEM_PACKAGES" -eq 1 ]]; then
  install_system_packages "$(detect_package_manager)"
else
  log "Skipping OS package install because --skip-system-packages was provided."
fi

check_python
check_venv_module
create_or_update_venv
smoke_test
report_players

cat <<EOF

Install complete.

Run:
  $PROJECT_ROOT/scripts/run.sh

For first login, do not paste secrets into chat. Enter the Jellyfin URL and authenticate inside the TUI.
EOF
