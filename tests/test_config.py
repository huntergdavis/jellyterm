import tempfile
import unittest
import stat
from pathlib import Path
from unittest.mock import patch

from jellyterm.config import (
    Config,
    load_config,
    normalize_server_url,
    save_config,
    server_url_candidates,
)


class ConfigTests(unittest.TestCase):
    def test_host_only_server_url_assumes_8096(self):
        self.assertEqual(normalize_server_url("jellyfin.local"), "http://jellyfin.local:8096")
        self.assertEqual(normalize_server_url("192.0.2.10"), "http://192.0.2.10:8096")

    def test_server_url_candidates_keep_reverse_proxy_url(self):
        self.assertEqual(
            server_url_candidates("https://media.example.com"),
            ["https://media.example.com:8096", "https://media.example.com"],
        )

    def test_save_and_load_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            original = Config(
                server_url="http://jellyfin",
                username="alice",
                user_id="user",
                token="token",
                device_id="device",
                player="vlc",
                accept_self_signed=True,
                tls_fingerprint="AA:BB cc",
            )

            save_config(original, path)
            loaded = load_config(path)

        self.assertEqual(loaded.server_url, original.server_url)
        self.assertEqual(loaded.username, original.username)
        self.assertEqual(loaded.user_id, original.user_id)
        self.assertEqual(loaded.token, original.token)
        self.assertEqual(loaded.device_id, original.device_id)
        self.assertEqual(loaded.player, original.player)
        self.assertEqual(loaded.accept_self_signed, original.accept_self_signed)
        self.assertEqual(loaded.tls_fingerprint, "aabbcc")

    def test_save_and_load_preserves_explicit_reverse_proxy_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            save_config(Config(server_url="https://media.example.com"), path)
            loaded = load_config(path)

        self.assertEqual(loaded.server_url, "https://media.example.com")

    def test_save_config_uses_restrictive_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "config.toml"

            save_config(Config(token="token"), path)

            file_mode = stat.S_IMODE(path.stat().st_mode)
            dir_mode = stat.S_IMODE(path.parent.stat().st_mode)

        self.assertEqual(file_mode, 0o600)
        self.assertEqual(dir_mode, 0o700)

    def test_load_config_falls_back_to_legacy_jellyfin_tui_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy_path = Path(tmp) / "jellyfin-tui" / "config.toml"
            save_config(Config(server_url="http://legacy", token="token"), legacy_path)

            with patch.dict("os.environ", {"XDG_CONFIG_HOME": tmp}):
                loaded = load_config()

        self.assertEqual(loaded.server_url, "http://legacy")
        self.assertEqual(loaded.token, "token")


if __name__ == "__main__":
    unittest.main()
