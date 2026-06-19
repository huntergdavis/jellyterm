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


@dataclass(frozen=True)
class PlayerBackend:
    name: str
    command: str
    available: bool
    foreground: bool = False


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
    if normalized == "mpv-terminal":
        command = shutil.which("mpv")
        return PlayerBackend("mpv-terminal", command or "mpv", bool(command), foreground=True)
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
    if backend.name == "mpv-terminal":
        return [
            backend.command,
            "--vo=tct",
            "--profile=sw-fast",
            "--force-window=no",
            "--term-osd-bar",
            f"--force-media-title={target.title}",
            target.url,
        ]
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
    try:
        completed = subprocess.run(command, check=False)
    except OSError as exc:
        raise PlayerError(f"Could not launch {backend.name}: {exc}") from exc
    return completed.returncode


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
