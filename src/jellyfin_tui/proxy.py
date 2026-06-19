from __future__ import annotations

import http.server
import secrets
import ssl
import threading
import urllib.error
import urllib.request

from .client import current_certificate_fingerprint
from .config import normalize_fingerprint
from .models import PlaybackTarget


FORWARDED_HEADERS = {
    "accept",
    "accept-encoding",
    "icy-metadata",
    "range",
    "user-agent",
}

RESPONSE_HEADERS = {
    "accept-ranges",
    "cache-control",
    "content-length",
    "content-range",
    "content-type",
    "etag",
    "last-modified",
}


class StreamProxy:
    def __init__(
        self,
        target: PlaybackTarget,
        timeout: float = 30.0,
        *,
        accept_self_signed: bool = False,
        tls_fingerprint: str = "",
    ):
        self.target = target
        self.timeout = timeout
        self.accept_self_signed = accept_self_signed
        self.tls_fingerprint = normalize_fingerprint(tls_fingerprint)
        self.ssl_context = None
        if accept_self_signed or tls_fingerprint:
            self.ssl_context = ssl._create_unverified_context()
        self.secret = secrets.token_urlsafe(32)
        self._server = _ProxyServer(("127.0.0.1", 0), _ProxyHandler, self)
        self._thread: threading.Thread | None = None
        self._closed = False

    def start(self) -> PlaybackTarget:
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="jellyfin-tui-stream-proxy",
            daemon=True,
        )
        self._thread.start()
        host, port = self._server.server_address
        return self.target.with_url(f"http://{host}:{port}/{self.secret}", token="")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=1.0)


class _ProxyServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True

    def __init__(self, address, handler, proxy: StreamProxy):
        super().__init__(address, handler)
        self.proxy = proxy


class _ProxyHandler(http.server.BaseHTTPRequestHandler):
    server: _ProxyServer

    def do_HEAD(self) -> None:
        self._proxy("HEAD")

    def do_GET(self) -> None:
        self._proxy("GET")

    def log_message(self, format: str, *args) -> None:
        return

    def _proxy(self, method: str) -> None:
        proxy = self.server.proxy
        if self.path.split("?", 1)[0] != f"/{proxy.secret}":
            self.send_error(404)
            return

        headers = {
            key: value
            for key, value in self.headers.items()
            if key.lower() in FORWARDED_HEADERS
        }
        headers["X-MediaBrowser-Token"] = proxy.target.token

        request = urllib.request.Request(
            proxy.target.url,
            headers=headers,
            method=method,
        )
        try:
            if proxy.tls_fingerprint:
                actual = current_certificate_fingerprint(proxy.target.server_url, proxy.timeout)
                if actual != proxy.tls_fingerprint:
                    self.send_error(502)
                    return
            with urllib.request.urlopen(
                request,
                timeout=proxy.timeout,
                context=proxy.ssl_context,
            ) as response:
                self._relay_response(response, method)
        except urllib.error.HTTPError as exc:
            self._relay_error(exc)
        except OSError:
            self.send_error(502)

    def _relay_response(self, response, method: str) -> None:
        self.send_response(response.status)
        for key, value in response.headers.items():
            if key.lower() in RESPONSE_HEADERS:
                self.send_header(key, value)
        self.end_headers()
        if method == "HEAD":
            return
        while True:
            chunk = response.read(1024 * 256)
            if not chunk:
                break
            try:
                self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                break

    def _relay_error(self, exc: urllib.error.HTTPError) -> None:
        self.send_response(exc.code)
        for key, value in exc.headers.items():
            if key.lower() in RESPONSE_HEADERS:
                self.send_header(key, value)
        self.end_headers()
