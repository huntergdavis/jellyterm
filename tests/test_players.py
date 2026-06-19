import unittest

from jellyterm.models import MediaItem, PlaybackTarget
from jellyterm.players import AUTO_ORDER, PlayerBackend, build_command, normalize_player


class PlayerTests(unittest.TestCase):
    def test_normalize_player_aliases(self):
        self.assertEqual(normalize_player("gstreamer"), "gst-play-1.0")
        self.assertEqual(normalize_player("xdg-open"), "system")
        self.assertEqual(normalize_player("terminal"), "mpv-terminal")
        self.assertEqual(normalize_player("mpv-term"), "mpv-terminal")
        self.assertEqual(normalize_player(None), "auto")

    def test_auto_order_prefers_mpv_terminal_and_keeps_ffplay_last(self):
        self.assertEqual(AUTO_ORDER[0], "mpv-terminal")
        self.assertEqual(AUTO_ORDER[-1], "ffplay")
        self.assertIn("system", AUTO_ORDER)

    def test_mpv_terminal_command_uses_terminal_video_output(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="http://127.0.0.1:10000/local-secret",
            token="",
            server_url="http://jellyfin",
            title="Movie",
        )

        command = build_command(PlayerBackend("mpv-terminal", "mpv", True, foreground=True), target)

        self.assertEqual(command[0], "mpv")
        self.assertIn("--vo=tct", command)
        self.assertIn("--term-osd-bar", command)
        self.assertEqual(command[-1], target.url)

    def test_vlc_command_has_title_and_controls_player(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="http://127.0.0.1:10000/local-secret",
            token="",
            server_url="http://jellyfin",
            title="Movie",
        )

        command = build_command(PlayerBackend("vlc", "vlc", True), target)

        self.assertEqual(command[0], "vlc")
        self.assertIn("--play-and-exit", command)
        self.assertEqual(command[-1], target.url)

    def test_mpv_command_includes_title_without_token_header(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="http://jellyfin/Videos/1/stream",
            token="token",
            server_url="http://jellyfin",
            title="Movie",
        )

        command = build_command(PlayerBackend("mpv", "mpv", True), target)

        self.assertIn("--force-media-title=Movie", command)
        self.assertFalse(any("X-MediaBrowser-Token" in part for part in command))
        self.assertEqual(command[-1], target.url)

    def test_mpv_command_uses_local_proxy_url(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="http://127.0.0.1:10000/local-secret",
            token="",
            server_url="http://jellyfin",
            title="Movie",
        )

        command = build_command(PlayerBackend("mpv", "mpv", True), target)

        self.assertFalse(any("X-MediaBrowser-Token" in part for part in command))
        self.assertEqual(command[-1], target.url)


if __name__ == "__main__":
    unittest.main()
