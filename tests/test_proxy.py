import unittest

from jellyfin_tui.models import MediaItem, PlaybackTarget
from jellyfin_tui.proxy import StreamProxy


class ProxyTests(unittest.TestCase):
    def test_proxy_url_does_not_expose_jellyfin_token(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="https://jellyfin.example/Videos/1/stream",
            token="secret-token",
            server_url="https://jellyfin.example",
            title="Movie",
        )
        proxy = StreamProxy(target)
        try:
            local_target = proxy.start()
        finally:
            proxy.close()

        self.assertTrue(local_target.url.startswith("http://127.0.0.1:"))
        self.assertNotIn("secret-token", local_target.url)
        self.assertEqual(local_target.token, "")

    def test_proxy_close_is_idempotent(self):
        target = PlaybackTarget(
            item=MediaItem(id="1", name="Movie", type="Movie"),
            url="https://jellyfin.example/Videos/1/stream",
            token="secret-token",
            server_url="https://jellyfin.example",
            title="Movie",
        )
        proxy = StreamProxy(target)
        proxy.start()

        proxy.close()
        proxy.close()


if __name__ == "__main__":
    unittest.main()
