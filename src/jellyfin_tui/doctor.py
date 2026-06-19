from __future__ import annotations

import getpass
import json
import ssl
import urllib.error
import urllib.request
from dataclasses import replace
from typing import Any

from . import __version__
from .auth import device_name, mediabrowser_header
from .config import Config, load_config, normalize_server_url, resolve_device_id, save_config


def diagnose_login() -> int:
    config = load_config()
    print("jellyfin-tui login diagnostic")
    print("No passwords or tokens are printed by this command.")
    print()

    server = input(f"Server [{config.server_url or 'localhost'}]: ").strip() or config.server_url or "localhost"
    server = normalize_server_url(server)
    config = replace(config, server_url=server, device_id=config.device_id or resolve_device_id())
    save_config(config)
    print(f"Server candidate: {server}")

    public_ok = _probe_public_info(config)
    if not public_ok:
        print()
        print("Public probe failed. Authentication is unlikely to work until the server URL is fixed.")
        return 1

    username = input(f"Username [{config.username}]: ") or config.username
    username = username.strip()
    if "\\" in username:
        print("Username contains a backslash; it will be sent exactly as typed.")
    else:
        print("Username will be sent exactly as typed; no server or domain prefix is added.")
    if not username:
        print("Username is required.")
        return 1

    password = getpass.getpass("Password: ")
    print()
    return _attempt_password_auth(config, username, password)


def _probe_public_info(config: Config) -> bool:
    print("Probing /System/Info/Public ...")
    try:
        status, body, _ = _request(
            config,
            "GET",
            "/System/Info/Public",
            authenticated=False,
        )
    except OSError as exc:
        print(f"  failed: {exc}")
        return False
    if status != 200:
        print(f"  failed: HTTP {status}")
        print(f"  body: {_excerpt(body)}")
        return False
    try:
        data = json.loads(body.decode("utf-8"))
    except json.JSONDecodeError:
        data = {}
    server_name = data.get("ServerName") or data.get("LocalAddress") or "Jellyfin"
    version = data.get("Version") or "unknown version"
    print(f"  ok: {server_name} ({version})")
    return True


def _attempt_password_auth(config: Config, username: str, password: str) -> int:
    print("Testing POST /Users/AuthenticateByName ...")
    print("  JSON body keys: Username, Pw")
    print("  Username: sent exactly as typed")
    print("  Password: hidden")
    print("  Auth identity headers: Authorization, X-Emby-Authorization")

    payload = {"Username": username, "Pw": password}
    status, body, headers = _request(
        config,
        "POST",
        "/Users/AuthenticateByName",
        payload=payload,
        authenticated=False,
    )
    print(f"  status: HTTP {status}")
    if status == 200:
        print("  ok: password login succeeded")
        try:
            data = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            data = {}
        token = data.get("AccessToken")
        user = data.get("User") or {}
        if token and user.get("Id"):
            updated = replace(
                config,
                username=username,
                token=str(token),
                user_id=str(user["Id"]),
            )
            save_config(updated)
            print("  saved: server URL and access token")
        return 0

    print(f"  response content-type: {headers.get('content-type', 'unknown')}")
    print(f"  body: {_excerpt(body)}")
    if status == 500:
        print()
        print("Likely causes:")
        print("  - Jellyfin auth provider/plugin threw internally.")
        print("  - Jellyfin failed creating/updating the device session.")
        print("  - User is disabled/locked or credentials are rejected but this server reports 500.")
        print("  - Server logs should show the real stack trace for this request.")
        print()
        print("Next best local test: use Quick Connect from scripts/run.sh to bypass password entry.")
    return 1


def _request(
    config: Config,
    method: str,
    path: str,
    *,
    payload: dict[str, Any] | None = None,
    authenticated: bool = True,
) -> tuple[int, bytes, dict[str, str]]:
    body = None
    headers = {
        "Accept": "application/json",
        "User-Agent": f"jellyfin-tui/{__version__}",
    }
    headers.update(_authorization_headers(config, authenticated))
    if authenticated and config.token:
        headers["X-MediaBrowser-Token"] = config.token
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        f"{config.server_url.rstrip('/')}{path}",
        data=body,
        headers=headers,
        method=method,
    )
    context = None
    if config.accept_self_signed or config.tls_fingerprint:
        context = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(request, timeout=15, context=context) as response:
            return response.status, response.read(), dict(response.headers.items())
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers.items())


def _authorization_headers(config: Config, include_token: bool) -> dict[str, str]:
    device = device_name()
    parts = {
        "Client": "jellyfin-tui",
        "Device": device,
        "DeviceId": config.device_id or resolve_device_id(),
        "Version": __version__,
    }
    if include_token and config.token:
        parts["Token"] = config.token
    header = mediabrowser_header(parts)
    return {
        "Authorization": header,
        "X-Emby-Authorization": header,
    }


def _excerpt(body: bytes, limit: int = 700) -> str:
    text = body.decode("utf-8", errors="replace").replace("\n", " ").strip()
    if not text:
        return "<empty>"
    if len(text) > limit:
        return text[:limit] + "..."
    return text
