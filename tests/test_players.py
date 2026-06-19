import unittest
from unittest.mock import patch

from jellyterm.models import MediaItem, PlaybackTarget
from jellyterm.players import (
    AUTO_ORDER,
    PlayerBackend,
    build_command,
    normalize_player,
    run_foreground,
    terminal_video_output,
)


class PlayerTests(unittest.TestCase):
    def test_normalize_player_aliases(self):
        self.assertEqual(normalize_player("gstreamer"), "gst-play-1.0")
        self.assertEqual(normalize_player("xdg-open"), "system")
        self.assertEqual(normalize_player("terminal"), "mpv-terminal")
        self.assertEqual(normalize_player("mpv-term"), "mpv-terminal")
        self.assertEqual(normalize_player("kitty"), "mpv-kitty")
        self.assertEqual(normalize_player("sixel"), "mpv-sixel")
        self.assertEqual(normalize_player(None), "auto")

    def test_auto_order_prefers_mpv_terminal_and_keeps_ffplay_last(self):
        self.assertEqual(AUTO_ORDER[0], "mpv-terminal")
        self.assertEqual(AUTO_ORDER[-1], "ffplay")
        self.assertIn("system", AUTO_ORDER)

    def test_mpv_terminal_command_uses_kitty_graphics_when_available(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="http://127.0.0.1:10000/local-secret",
            token="",
            server_url="http://jellyfin",
            title="Movie",
        )

        command = build_command(
            PlayerBackend("mpv-terminal", "mpv", True, foreground=True, terminal_vo="kitty"),
            target,
        )

        self.assertEqual(command[0], "mpv")
        self.assertIn("--vo=kitty", command)
        self.assertIn("--vo-kitty-alt-screen=yes", command)
        self.assertIn("--terminal=yes", command)
        self.assertIn("--input-terminal=yes", command)
        self.assertIn("--input-default-bindings=yes", command)
        self.assertIn("--term-osd-bar", command)
        self.assertEqual(command[-1], target.url)

    def test_run_foreground_treats_ctrl_c_as_stopped_playback(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="http://127.0.0.1:10000/local-secret",
            token="",
            server_url="http://jellyfin",
            title="Movie",
        )

        class InterruptedProcess:
            def __init__(self):
                self.returncode = None
                self.terminated = False

            def wait(self, timeout=None):
                if timeout is None:
                    raise KeyboardInterrupt
                self.returncode = -15
                return self.returncode

            def poll(self):
                return self.returncode

            def terminate(self):
                self.terminated = True

            def kill(self):
                self.returncode = -9

        process = InterruptedProcess()

        with patch("jellyterm.players.subprocess.Popen", return_value=process):
            code = run_foreground(
                PlayerBackend("mpv-terminal", "mpv", True, foreground=True, terminal_vo="kitty"),
                target,
            )

        self.assertEqual(code, 130)
        self.assertTrue(process.terminated)

    def test_mpv_tct_command_keeps_text_mode_fallback(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="http://127.0.0.1:10000/local-secret",
            token="",
            server_url="http://jellyfin",
            title="Movie",
        )

        command = build_command(
            PlayerBackend("mpv-tct", "mpv", True, foreground=True, terminal_vo="tct"),
            target,
        )

        self.assertIn("--vo=tct", command)
        self.assertIn("--vo-tct-buffering=frame", command)

    def test_terminal_video_output_prefers_konsole_graphics(self):
        with patch.dict("os.environ", {"KONSOLE_VERSION": "250400"}, clear=True):
            self.assertEqual(terminal_video_output(), "kitty")

    def test_terminal_video_output_can_be_forced(self):
        with patch.dict("os.environ", {"JELLYTERM_MPV_VO": "sixel", "KONSOLE_VERSION": "250400"}, clear=True):
            self.assertEqual(terminal_video_output(), "sixel")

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
