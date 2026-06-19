from __future__ import annotations

import os
import platform
import shutil
import signal
import subprocess
from dataclasses import dataclass

from .models import PlaybackTarget


PLAYER_ALIASES = {
    "gstreamer": "gst-play-1.0",
    "gst": "gst-play-1.0",
    "terminal": "mpv-terminal",
    "term": "mpv-terminal",
    "mpv-term": "mpv-terminal",
    "kitty": "mpv-kitty",
    "sixel": "mpv-sixel",
    "tct": "mpv-tct",
    "system": "system",
    "xdg-open": "system",
    "open": "system",
    "start": "system",
}

AUTO_ORDER = ["mpv-terminal", "vlc", "system", "mpv", "gst-play-1.0", "ffplay"]
VIDEO_MIME_TYPES = (
    "video/mp4",
    "video/x-matroska",
    "video/x-msvideo",
    "video/webm",
    "application/vnd.apple.mpegurl",
)
TERMINAL_VIDEO_OUTPUTS = {
    "mpv-terminal": "auto",
    "mpv-kitty": "kitty",
    "mpv-sixel": "sixel",
    "mpv-tct": "tct",
}
TERMINAL_GRAPHICS_HINTS = {
    "GHOSTTY_RESOURCES_DIR",
    "KONSOLE_VERSION",
    "KITTY_WINDOW_ID",
    "WEZTERM_EXECUTABLE",
}


@dataclass(frozen=True)
class PlayerBackend:
    name: str
    command: str
    available: bool
    foreground: bool = False
    terminal_vo: str = ""


class PlayerError(RuntimeError):
    pass


def normalize_player(name: str | None) -> str:
    raw = (name or "auto").strip().lower()
    return PLAYER_ALIASES.get(raw, raw)


def system_opener() -> str | None:
    system = platform.system()
    if system == "Darwin":
        return shutil.which("open")
    if system == "Windows":
        return "start"
    return shutil.which("xdg-open")


def system_default_handler() -> str | None:
    if platform.system() == "Darwin":
        return "macOS default media app"
    if platform.system() == "Windows":
        return "Windows default media app"
    xdg_mime = shutil.which("xdg-mime")
    if not xdg_mime:
        return None
    for mime_type in VIDEO_MIME_TYPES:
        try:
            value = subprocess.check_output(
                [xdg_mime, "query", "default", mime_type],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=1,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if value:
            return value
    return None


def available_backend(name: str) -> PlayerBackend:
    normalized = normalize_player(name)
    if normalized in TERMINAL_VIDEO_OUTPUTS:
        command = shutil.which("mpv")
        terminal_vo = TERMINAL_VIDEO_OUTPUTS[normalized]
        if terminal_vo == "auto":
            terminal_vo = terminal_video_output()
        return PlayerBackend(normalized, command or "mpv", bool(command), foreground=True, terminal_vo=terminal_vo)
    if normalized == "system":
        opener = system_opener()
        return PlayerBackend("system", opener or "system", bool(opener or platform.system() == "Windows"))
    command = shutil.which(normalized)
    return PlayerBackend(normalized, command or normalized, bool(command))


def resolve_player(configured: str | None) -> PlayerBackend:
    env_player = os.environ.get("JELLYTERM_PLAYER") or os.environ.get("JELLYFIN_TUI_PLAYER")
    requested = normalize_player(env_player or configured or "auto")
    if requested != "auto":
        backend = available_backend(requested)
        if not backend.available:
            raise PlayerError(f"Player backend '{requested}' is not available on PATH.")
        return backend
    for candidate in AUTO_ORDER:
        backend = available_backend(candidate)
        if backend.available:
            return backend
    raise PlayerError("No supported player found. Install mpv, vlc, gst-play-1.0, ffplay, or xdg-open.")


def build_command(backend: PlayerBackend, target: PlaybackTarget) -> list[str]:
    if backend.name in TERMINAL_VIDEO_OUTPUTS:
        driver = backend.terminal_vo or terminal_video_output()
        command = [
            backend.command,
            f"--vo={driver}",
            "--profile=sw-fast",
            "--force-window=no",
            "--terminal=yes",
            "--input-terminal=yes",
            "--input-default-bindings=yes",
            "--term-osd-bar",
            f"--force-media-title={target.title}",
        ]
        command.extend(_terminal_vo_options(driver))
        command.append(target.url)
        return command
    if backend.name == "mpv":
        return [
            backend.command,
            "--force-window=yes",
            f"--force-media-title={target.title}",
            target.url,
        ]
    if backend.name == "vlc":
        return [
            backend.command,
            "--started-from-file",
            "--play-and-exit",
            "--meta-title",
            target.title,
            target.url,
        ]
    if backend.name == "gst-play-1.0":
        return [backend.command, target.url]
    if backend.name == "ffplay":
        return [
            backend.command,
            "-autoexit",
            "-window_title",
            target.title,
            target.url,
        ]
    if backend.name == "system":
        if platform.system() == "Windows":
            return ["cmd", "/c", "start", "", target.url]
        return [backend.command, target.url]
    raise PlayerError(f"Unsupported player backend '{backend.name}'.")


def launch(backend: PlayerBackend, target: PlaybackTarget) -> subprocess.Popen[bytes]:
    command = build_command(backend, target)
    try:
        return subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise PlayerError(f"Could not launch {backend.name}: {exc}") from exc


def run_foreground(backend: PlayerBackend, target: PlaybackTarget) -> int:
    command = build_command(backend, target)
    process: subprocess.Popen[bytes] | None = None
    try:
        process = subprocess.Popen(command)
        return process.wait()
    except KeyboardInterrupt:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=0.75)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        return 130
    except OSError as exc:
        raise PlayerError(f"Could not launch {backend.name}: {exc}") from exc


def terminal_video_output() -> str:
    configured = os.environ.get("JELLYTERM_MPV_VO", "").strip().lower()
    if configured in {"kitty", "sixel", "tct"}:
        return configured
    term = os.environ.get("TERM", "").lower()
    if "xterm-kitty" in term:
        return "kitty"
    if any(os.environ.get(name) for name in TERMINAL_GRAPHICS_HINTS):
        return "kitty"
    return "tct"


def _terminal_vo_options(driver: str) -> list[str]:
    if driver == "kitty":
        return [
            "--vo-kitty-alt-screen=yes",
            "--vo-kitty-config-clear=yes",
        ]
    if driver == "sixel":
        return [
            "--vo-sixel-buffered=yes",
            "--vo-sixel-dither=fs",
        ]
    return [
        "--vo-tct-algo=half-blocks",
        "--vo-tct-buffering=frame",
    ]


def stop(process: subprocess.Popen[bytes], timeout: float = 1.5) -> None:
    if process.poll() is not None:
        return
    try:
        if platform.system() == "Windows":
            process.terminate()
        else:
            os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=timeout)
    except (OSError, ProcessLookupError, subprocess.TimeoutExpired):
        try:
            if platform.system() == "Windows":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=timeout)
        except (OSError, ProcessLookupError):
            pass
        except subprocess.TimeoutExpired:
            pass
