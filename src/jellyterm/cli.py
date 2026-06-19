from __future__ import annotations

import argparse

from .config import Config, config_path, load_config, normalize_server_url, save_config
from .doctor import diagnose_login
from .ui import run_curses


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Browse Jellyfin from the terminal.")
    parser.add_argument(
        "--player",
        help=(
            "Override player backend: auto, mpv-terminal, mpv-kitty, mpv-sixel, "
            "mpv-tct, vlc, system, mpv, gst-play-1.0, ffplay"
        ),
    )
    parser.add_argument("--server", help="Set and cache Jellyfin server URL")
    parser.add_argument("--reset-login", action="store_true", help="Forget the saved token and show the login menu")
    parser.add_argument("--diagnose-login", action="store_true", help="Run a local sanitized login diagnostic")
    args = parser.parse_args(argv)

    if args.diagnose_login:
        return diagnose_login()

    config = load_config()
    if args.player:
        config.player = args.player
    if args.server:
        config.server_url = normalize_server_url(args.server)
        save_config(config)
    if args.reset_login:
        config.username = ""
        config.user_id = ""
        config.token = ""
        save_config(config)
    run_curses(config)
    return 0


__all__ = ["main", "Config", "config_path"]
