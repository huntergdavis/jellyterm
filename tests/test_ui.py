import unittest

from jellyterm.ui import CursesUI


class UITests(unittest.TestCase):
    def test_footer_line_marks_player_hotkey(self):
        line, underline_index = CursesUI._footer_line("50 of 421 items", "mpv-terminal", 80)

        self.assertIn("player: mpv-terminal", line)
        self.assertEqual(line[underline_index], "p")
        self.assertEqual(line[underline_index : underline_index + len("player")], "player")

    def test_footer_line_reserves_player_hint_when_status_is_long(self):
        line, underline_index = CursesUI._footer_line("Loading " + ("items " * 30), "mpv-terminal", 60)

        self.assertLessEqual(len(line), 60)
        self.assertIn("player: mpv-terminal", line)
        self.assertEqual(line[underline_index], "p")
        self.assertIn("...", line)


if __name__ == "__main__":
    unittest.main()
