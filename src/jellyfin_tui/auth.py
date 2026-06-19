from __future__ import annotations

import socket
import urllib.parse
from collections.abc import Mapping


def device_name() -> str:
    value = safe_header_text(socket.gethostname())
    return value or "terminal"


def safe_header_text(value: object) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ").strip()


def encode_auth_value(value: object) -> str:
    return urllib.parse.quote(safe_header_text(value), safe="")


def mediabrowser_header(parts: Mapping[str, object]) -> str:
    encoded = (f'{key}="{encode_auth_value(value)}"' for key, value in parts.items())
    return "MediaBrowser " + ", ".join(encoded)
