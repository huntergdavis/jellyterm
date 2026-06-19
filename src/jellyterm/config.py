from __future__ import annotations

import os
import socket
import tomllib
import urllib.parse
import uuid
from dataclasses import dataclass
from getpass import getuser
from pathlib import Path


APP_NAME = "jellyterm"
LEGACY_APP_NAME = "jellyfin-tui"
DEFAULT_JELLYFIN_PORT = 8096


@dataclass
class Config:
    server_url: str = ""
    username: str = ""
    user_id: str = ""
    token: str = ""
    device_id: str = ""
    player: str = "auto"
    accept_self_signed: bool = False
    tls_fingerprint: str = ""

    @property
    def has_login(self) -> bool:
        return bool(self.server_url and self.username and self.token and self.user_id)


def config_dir() -> Path:
    return _config_dir(APP_NAME)


def legacy_config_dir() -> Path:
    return _config_dir(LEGACY_APP_NAME)


def _config_dir(app_name: str) -> Path:
    root = os.environ.get("XDG_CONFIG_HOME")
    if root:
        return Path(root) / app_name
    return Path.home() / ".config" / app_name


def config_path() -> Path:
    return config_dir() / "config.toml"


def legacy_config_path() -> Path:
    return legacy_config_dir() / "config.toml"


def load_config(path: Path | None = None) -> Config:
    path = path or _load_config_path()
    if not path.exists():
        return Config(device_id=default_device_id())
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return Config(
        server_url=str(data.get("server_url", "")).rstrip("/"),
        username=str(data.get("username", "")),
        user_id=str(data.get("user_id", "")),
        token=str(data.get("token", "")),
        device_id=str(data.get("device_id", "")) or default_device_id(),
        player=str(data.get("player", "auto")),
        accept_self_signed=bool(data.get("accept_self_signed", False)),
        tls_fingerprint=normalize_fingerprint(str(data.get("tls_fingerprint", ""))),
    )


def save_config(config: Config, path: Path | None = None) -> None:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    body = "\n".join(
        [
            f'server_url = "{_escape(config.server_url.rstrip("/") if config.server_url else "")}"',
            f'username = "{_escape(config.username)}"',
            f'user_id = "{_escape(config.user_id)}"',
            f'token = "{_escape(config.token)}"',
            f'device_id = "{_escape(config.device_id or default_device_id())}"',
            f'player = "{_escape(config.player or "auto")}"',
            f"accept_self_signed = {str(config.accept_self_signed).lower()}",
            f'tls_fingerprint = "{normalize_fingerprint(config.tls_fingerprint)}"',
            "",
        ]
    )
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(body)
    finally:
        try:
            path.chmod(0o600)
        except OSError:
            pass


def default_device_id() -> str:
    return resolve_device_id()


def resolve_device_id() -> str:
    seed = f"{socket.gethostname()}:{getuser()}:jellyterm"
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, seed))


def _load_config_path() -> Path:
    path = config_path()
    if path.exists():
        return path
    legacy_path = legacy_config_path()
    if legacy_path.exists():
        return legacy_path
    return path


def new_device_id() -> str:
    return str(uuid.uuid4())


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def normalize_fingerprint(value: str) -> str:
    return "".join(char.lower() for char in value if char.lower() in "0123456789abcdef")


def normalize_server_url(value: str, *, default_port: int = DEFAULT_JELLYFIN_PORT) -> str:
    candidates = server_url_candidates(value, default_port=default_port)
    if not candidates:
        return ""
    return candidates[0]


def server_url_candidates(value: str, *, default_port: int = DEFAULT_JELLYFIN_PORT) -> list[str]:
    raw = value.strip().rstrip("/")
    if not raw:
        return []

    explicit_scheme = "://" in raw
    raw_values = [raw] if explicit_scheme else [f"http://{raw}", f"https://{raw}"]
    candidates: list[str] = []

    for raw_value in raw_values:
        parsed = urllib.parse.urlsplit(raw_value)
        if not parsed.scheme or not parsed.netloc:
            continue
        if parsed.username or parsed.password:
            raise ValueError("Do not include usernames or passwords in the Jellyfin server URL.")
        try:
            parsed.port
        except ValueError as exc:
            raise ValueError("Invalid port in Jellyfin server URL.") from exc

        with_default_port = _url_with_port(parsed, default_port)
        _append_unique(candidates, with_default_port)
        if explicit_scheme and parsed.port is None:
            _append_unique(candidates, _url_from_parts(parsed))
        if not explicit_scheme and parsed.port is None:
            _append_unique(candidates, _url_from_parts(parsed))

    return candidates


def _url_with_port(parsed: urllib.parse.SplitResult, port: int) -> str:
    if parsed.port is not None:
        return _url_from_parts(parsed)
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{port}"
    return _url_from_parts(parsed._replace(netloc=netloc))


def _url_from_parts(parsed: urllib.parse.SplitResult) -> str:
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _append_unique(values: list[str], value: str) -> None:
    if value and value not in values:
        values.append(value)
