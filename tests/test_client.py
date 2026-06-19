import unittest
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from jellyterm.client import JellyfinClient, resolve_server_url
from jellyterm.config import Config
from jellyterm.models import MediaItem


class FakeClient(JellyfinClient):
    def __init__(self, config, responses):
        super().__init__(config)
        self.responses = responses
        self.calls = []

    def _request_json(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        return self.responses.pop(0)


class ClientTests(unittest.TestCase):
    def test_auth_headers_include_modern_and_legacy_client_identity(self):
        client = JellyfinClient(Config(device_id="device-id", token="token"))

        headers = client._authorization_headers(include_token=True)

        self.assertIn("Authorization", headers)
        self.assertIn("X-Emby-Authorization", headers)
        self.assertIn('Client="jellyterm"', headers["Authorization"])
        self.assertIn('DeviceId="device-id"', headers["Authorization"])
        self.assertIn('Token="token"', headers["Authorization"])
        self.assertEqual(headers["X-Emby-Client"], "jellyterm")
        self.assertEqual(headers["X-Emby-Device-Id"], "device-id")

    def test_minimal_auth_headers_match_reference_clients(self):
        client = JellyfinClient(Config(device_id="device-id", token="token"))

        headers = client._authorization_headers(include_token=False, style="minimal")

        self.assertEqual(list(headers), ["X-Emby-Authorization"])
        self.assertIn('Client="jellyterm"', headers["X-Emby-Authorization"])
        self.assertIn('DeviceId="device-id"', headers["X-Emby-Authorization"])
        self.assertNotIn("Token=", headers["X-Emby-Authorization"])

    def test_login_auth_headers_cover_current_and_legacy_clients(self):
        client = JellyfinClient(Config(device_id="device-id", token="token"))

        headers = client._authorization_headers(include_token=False, style="login")

        self.assertEqual(set(headers), {"Authorization", "X-Emby-Authorization"})
        self.assertEqual(headers["Authorization"], headers["X-Emby-Authorization"])
        self.assertIn('Client="jellyterm"', headers["Authorization"])
        self.assertIn('DeviceId="device-id"', headers["Authorization"])
        self.assertNotIn("Token=", headers["Authorization"])

    def test_auth_header_values_are_encoded_and_device_id_is_never_empty(self):
        client = JellyfinClient(Config(device_id=""))

        with patch("jellyterm.auth.socket.gethostname", return_value='bad host",x'):
            headers = client._authorization_headers(include_token=False, style="login")

        header = headers["Authorization"]
        self.assertIn('Device="bad%20host%22%2Cx"', header)
        self.assertNotIn('DeviceId=""', header)

    def test_password_auth_posts_reference_body_without_token(self):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                calls.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers.items()),
                        "body": json.loads(body.decode("utf-8")),
                    }
                )
                response = json.dumps(
                    {"AccessToken": "token", "User": {"Id": "user-id"}}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            client = JellyfinClient(Config(server_url=f"http://127.0.0.1:{port}"))
            result = client.authenticate("server\\alice", "p@ss(word)")
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(result.token, "token")
        self.assertEqual(result.user_id, "user-id")
        self.assertTrue(result.device_id)
        self.assertEqual(calls[0]["path"], "/Users/AuthenticateByName")
        self.assertEqual(calls[0]["body"], {"Username": "server\\alice", "Pw": "p@ss(word)"})
        self.assertIn("Authorization", calls[0]["headers"])
        self.assertIn("X-Emby-Authorization", calls[0]["headers"])
        self.assertNotIn("X-MediaBrowser-Token", calls[0]["headers"])
        self.assertNotIn("Token=", calls[0]["headers"]["Authorization"])

    def test_quick_connect_auth_updates_config(self):
        config = Config(server_url="http://jellyfin", device_id="device")
        client = FakeClient(
            config,
            [
                {
                    "AccessToken": "token",
                    "User": {"Id": "user-id", "Name": "alice"},
                }
            ],
        )

        result = client.authenticate_with_quick_connect("secret")

        self.assertEqual(result.token, "token")
        self.assertEqual(result.user_id, "user-id")
        self.assertEqual(result.username, "alice")
        self.assertEqual(client.calls[0][1], "/Users/AuthenticateWithQuickConnect")
        self.assertEqual(client.calls[0][2]["payload"], {"Secret": "secret"})

    def test_playback_target_omits_token_from_url_and_uses_media_source(self):
        config = Config(
            server_url="http://jellyfin",
            token="token",
            user_id="user",
            device_id="device",
        )
        client = JellyfinClient(config)
        item = MediaItem.from_api(
            {
                "Id": "item-id",
                "Name": "Movie",
                "Type": "Movie",
                "MediaType": "Video",
                "MediaSources": [{"Id": "source-id"}],
            }
        )

        target = client.playback_target(item)
        parsed = urlparse(target.url)
        params = parse_qs(parsed.query)

        self.assertEqual(parsed.path, "/Videos/item-id/stream")
        self.assertNotIn("api_key", params)
        self.assertEqual(params["mediaSourceId"], ["source-id"])
        self.assertEqual(target.title, "Movie")

    def test_items_page_requests_one_bounded_page(self):
        client = FakeClient(
            Config(user_id="user-id"),
            [
                {
                    "Items": [{"Id": "item-1", "Name": "Album 1", "Type": "MusicAlbum"}],
                    "TotalRecordCount": "10001",
                }
            ],
        )

        page = client.items_page(parent_id="library-id", start_index=100, limit=1000)

        self.assertEqual(len(page.items), 1)
        self.assertEqual(page.total, 10001)
        self.assertTrue(page.has_more)
        self.assertEqual(page.next_start, 101)
        method, path, kwargs = client.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(path, "/Users/user-id/Items")
        self.assertEqual(kwargs["params"]["ParentId"], "library-id")
        self.assertEqual(kwargs["params"]["StartIndex"], "100")
        self.assertEqual(kwargs["params"]["Limit"], "200")

    def test_items_without_limit_requests_one_default_page(self):
        client = FakeClient(
            Config(user_id="user-id"),
            [{"Items": [{"Id": "item-1", "Name": "Album 1", "Type": "MusicAlbum"}]}],
        )

        items = client.items(parent_id="library-id")

        self.assertEqual(len(items), 1)
        method, path, kwargs = client.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(path, "/Users/user-id/Items")
        self.assertEqual(kwargs["params"]["ParentId"], "library-id")
        self.assertEqual(kwargs["params"]["Limit"], "50")
        self.assertNotIn("StartIndex", kwargs["params"])

    def test_children_page_uses_paged_parent_items_for_generic_containers(self):
        client = FakeClient(
            Config(user_id="user-id"),
            [{"Items": [], "TotalRecordCount": 0}],
        )
        album = MediaItem.from_api({"Id": "album-id", "Name": "Album", "Type": "MusicAlbum"})

        page = client.children_page(album, start_index=200, limit=50)

        self.assertEqual(page.items, [])
        method, path, kwargs = client.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(path, "/Users/user-id/Items")
        self.assertEqual(kwargs["params"]["ParentId"], "album-id")
        self.assertEqual(kwargs["params"]["StartIndex"], "200")
        self.assertEqual(kwargs["params"]["Limit"], "50")

    def test_playback_target_fetches_full_item_details_when_browse_item_is_lightweight(self):
        client = FakeClient(
            Config(server_url="http://jellyfin", user_id="user-id", token="token"),
            [
                {
                    "Id": "movie-id",
                    "Name": "Movie",
                    "Type": "Movie",
                    "MediaType": "Video",
                    "MediaSources": [{"Id": "source-id"}],
                }
            ],
        )
        item = MediaItem.from_api({"Id": "movie-id", "Name": "Movie", "Type": "Movie", "MediaType": "Video"})

        target = client.playback_target(item)

        parsed = urlparse(target.url)
        params = parse_qs(parsed.query)
        self.assertEqual(client.calls[0][1], "/Users/user-id/Items/movie-id")
        self.assertIn("ChildCount", client.calls[0][2]["params"]["Fields"].split(","))
        self.assertEqual(params["mediaSourceId"], ["source-id"])

    def test_item_details_request_includes_rich_metadata_fields(self):
        client = FakeClient(
            Config(server_url="http://jellyfin", user_id="user-id", token="token"),
            [{"Id": "movie-id", "Name": "Movie", "Type": "Movie"}],
        )

        client.item("movie-id")

        fields = set(client.calls[0][2]["params"]["Fields"].split(","))
        self.assertIn("Overview", fields)
        self.assertIn("People", fields)
        self.assertIn("Studios", fields)
        self.assertIn("Artists", fields)
        self.assertIn("OfficialRating", fields)

    def test_similar_items_requests_bounded_related_items(self):
        client = FakeClient(
            Config(server_url="http://jellyfin", user_id="user-id", token="token"),
            [
                {
                    "Items": [
                        {"Id": "related-1", "Name": "Related Movie", "Type": "Movie"},
                    ]
                }
            ],
        )

        related = client.similar_items("movie-id", limit=50)

        self.assertEqual(related[0].name, "Related Movie")
        method, path, kwargs = client.calls[0]
        self.assertEqual(method, "GET")
        self.assertEqual(path, "/Items/movie-id/Similar")
        self.assertEqual(kwargs["params"]["UserId"], "user-id")
        self.assertEqual(kwargs["params"]["Limit"], "20")
        self.assertIn("Fields", kwargs["params"])

    def test_resolve_server_url_uses_public_info_probe(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/System/Info/Public":
                    body = json.dumps({"ServerName": "test"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_error(404)

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            resolved, errors, found = resolve_server_url(
                Config(device_id="device"),
                f"http://127.0.0.1:{port}",
            )
        finally:
            server.shutdown()
            server.server_close()

        self.assertTrue(found)
        self.assertEqual(errors, [])
        self.assertEqual(resolved, f"http://127.0.0.1:{port}")

    def test_resolve_server_url_preserves_explicit_url_when_probe_fails(self):
        resolved, errors, found = resolve_server_url(
            Config(device_id="device"),
            "https://127.0.0.1",
            timeout=0.2,
        )

        self.assertFalse(found)
        self.assertTrue(errors)
        self.assertEqual(resolved, "https://127.0.0.1")


if __name__ == "__main__":
    unittest.main()
