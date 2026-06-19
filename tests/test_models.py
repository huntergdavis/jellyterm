import unittest

from jellyterm.models import MediaItem


class ModelTests(unittest.TestCase):
    def test_media_item_parses_rich_metadata(self):
        item = MediaItem.from_api(
            {
                "Id": "album-id",
                "Name": "Album",
                "Type": "MusicAlbum",
                "AlbumArtist": "Album Artist",
                "Artists": ["Artist One", "Artist Two"],
                "Genres": ["Rock"],
                "Studios": [{"Name": "Studio One"}],
                "Tags": ["favorite"],
                "People": [{"Name": "Director One", "Type": "Director"}],
                "CommunityRating": 8.25,
                "CriticRating": 91,
                "OfficialRating": "PG-13",
                "PremiereDate": "1999-03-31T00:00:00.0000000Z",
            }
        )

        self.assertEqual(item.album_artist, "Album Artist")
        self.assertEqual(item.artists, ("Artist One", "Artist Two"))
        self.assertEqual(item.genres, ("Rock",))
        self.assertEqual(item.studios, ("Studio One",))
        self.assertEqual(item.tags, ("favorite",))
        self.assertEqual(item.people[0]["Name"], "Director One")
        self.assertEqual(item.community_rating, 8.25)
        self.assertEqual(item.critic_rating, 91.0)
        self.assertEqual(item.official_rating, "PG-13")
        self.assertEqual(item.premiere_date, "1999-03-31T00:00:00.0000000Z")


if __name__ == "__main__":
    unittest.main()
