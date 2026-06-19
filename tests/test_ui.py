import unittest

from jellyterm.models import MediaItem
from jellyterm.ui import CursesUI, ItemDetails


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

    def test_detail_lines_show_loading_before_lazy_details_arrive(self):
        item = MediaItem.from_api({"Id": "movie-id", "Name": "Movie", "Type": "Movie"})

        lines = CursesUI._detail_lines(item, None, 48)

        self.assertIn("Movie", lines)
        self.assertIn("Loading details...", lines)

    def test_detail_lines_include_rich_metadata_and_related_items(self):
        selected = MediaItem.from_api({"Id": "movie-id", "Name": "Movie", "Type": "Movie"})
        full = MediaItem.from_api(
            {
                "Id": "movie-id",
                "Name": "Movie",
                "Type": "Movie",
                "Overview": "<p>A full plot description.</p>",
                "Genres": ["Drama", "Mystery"],
                "Studios": [{"Name": "Studio One"}],
                "People": [
                    {"Name": "Director One", "Type": "Director"},
                    {"Name": "Writer One", "Type": "Writer"},
                    {"Name": "Actor One", "Type": "Actor"},
                ],
                "CommunityRating": 7.75,
                "OfficialRating": "PG",
                "PremiereDate": "1947-05-04T00:00:00.0000000Z",
            }
        )
        related = MediaItem.from_api(
            {"Id": "related-id", "Name": "Related Movie", "Type": "Movie", "ProductionYear": 1948}
        )

        lines = CursesUI._detail_lines(selected, ItemDetails(full, (related,)), 48)
        rendered = "\n".join(lines)

        self.assertIn("Director One", rendered)
        self.assertIn("Writer One", rendered)
        self.assertIn("Actor One", rendered)
        self.assertIn("Drama, Mystery", rendered)
        self.assertIn("A full plot description.", rendered)
        self.assertIn("Related Movie (1948)", rendered)
        self.assertIn("PG | 7.8/10", rendered)


if __name__ == "__main__":
    unittest.main()
