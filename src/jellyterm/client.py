from __future__ import annotations

import json
import hashlib
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from typing import Any

from . import __version__
from .auth import device_name, mediabrowser_header
from .config import Config, normalize_fingerprint, resolve_device_id, server_url_candidates
from .formatting import playback_title
from .models import Library, MediaItem, MediaPage, PlaybackTarget, QuickConnectSession


DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200


ITEM_FIELDS = ",".join(
    [
        "Album",
        "AlbumArtist",
        "AlbumArtists",
        "ArtistItems",
        "Artists",
        "ChildCount",
        "CommunityRating",
        "Container",
        "CriticRating",
        "DateCreated",
        "EndDate",
        "Genres",
        "IndexNumber",
        "MediaSources",
        "MediaStreams",
        "OfficialRating",
        "Overview",
        "ParentIndexNumber",
        "Path",
        "People",
        "PremiereDate",
        "PrimaryImageAspectRatio",
        "ProductionYear",
        "ProviderIds",
        "RecursiveItemCount",
        "RunTimeTicks",
        "SeasonName",
        "SeriesId",
        "SeriesName",
        "SortName",
        "Studios",
        "Tags",
        "UserData",
    ]
)

BROWSE_ITEM_FIELDS = ",".join(
    [
        "ChildCount",
        "Container",
        "DateCreated",
        "Genres",
        "IndexNumber",
        "ParentIndexNumber",
        "ProductionYear",
        "RecursiveItemCount",
        "RunTimeTicks",
        "SeasonName",
        "SeriesId",
        "SeriesName",
        "SortName",
        "UserData",
    ]
)

SEARCH_TYPES = ",".join(
    [
        "Audio",
        "BoxSet",
        "Episode",
        "Folder",
        "Movie",
        "MusicAlbum",
        "MusicArtist",
        "MusicVideo",
        "Photo",
        "PhotoAlbum",
        "Playlist",
        "Season",
        "Series",
        "Video",
    ]
)


class JellyfinError(RuntimeError):
    pass


class AuthenticationError(JellyfinError):
    pass


class TLSFingerprintError(JellyfinError):
    pass


class JellyfinClient:
    def __init__(self, config: Config, timeout: float = 30.0):
        self.config = config
        self.timeout = timeout
        self._ssl_context = None
        if config.accept_self_signed or config.tls_fingerprint:
            self._ssl_context = ssl._create_unverified_context()

    def authenticate(self, username: str, password: str) -> Config:
        payload = {"Username": username, "Pw": password}
        data = self._request_json(
            "POST",
            "/Users/AuthenticateByName",
            payload=payload,
            authenticated=False,
            auth_style="login",
        )
        user = data.get("User") or {}
        token = str(data.get("AccessToken") or "")
        user_id = str(user.get("Id") or "")
        if not token or not user_id:
            raise AuthenticationError("Jellyfin did not return an access token.")
        self.config = replace(
            self.config,
            username=username,
            token=token,
            user_id=user_id,
            device_id=self._device_id(),
        )
        return self.config

    def quick_connect_enabled(self) -> bool:
        data = self._request_json(
            "GET",
            "/QuickConnect/Enabled",
            authenticated=False,
            raw_scalar=True,
        )
        if isinstance(data, bool):
            return data
        return bool(data)

    def quick_connect_initiate(self) -> QuickConnectSession:
        data = self._request_json(
            "POST",
            "/QuickConnect/Initiate",
            authenticated=False,
        )
        session = QuickConnectSession.from_api(data)
        if not session.code or not session.secret:
            raise AuthenticationError("Jellyfin did not return a Quick Connect code.")
        return session

    def quick_connect_state(self, secret: str) -> QuickConnectSession:
        data = self._request_json(
            "GET",
            "/QuickConnect/Connect",
            params={"secret": secret},
            authenticated=False,
        )
        return QuickConnectSession.from_api(data)

    def authenticate_with_quick_connect(self, secret: str) -> Config:
        data = self._request_json(
            "POST",
            "/Users/AuthenticateWithQuickConnect",
            payload={"Secret": secret},
            authenticated=False,
        )
        user = data.get("User") or {}
        token = str(data.get("AccessToken") or "")
        user_id = str(user.get("Id") or "")
        username = str(user.get("Name") or self.config.username)
        if not token or not user_id:
            raise AuthenticationError("Jellyfin did not return an access token.")
        self.config = replace(
            self.config,
            username=username,
            token=token,
            user_id=user_id,
        )
        return self.config

    def ping(self) -> None:
        self._request_json("GET", "/System/Info")

    def public_system_info(self) -> dict[str, Any]:
        data = self._request_json("GET", "/System/Info/Public", authenticated=False)
        if not isinstance(data, dict):
            raise JellyfinError("Jellyfin returned an unexpected public system info response.")
        return data

    def libraries(self) -> list[Library]:
        data = self._request_json(
            "GET",
            f"/Users/{urllib.parse.quote(self.config.user_id)}/Views",
            params={"IncludeExternalContent": "false"},
        )
        libraries = []
        for item in data.get("Items", []):
            libraries.append(
                Library(
                    id=str(item.get("Id", "")),
                    name=str(item.get("Name") or "Untitled"),
                    collection_type=item.get("CollectionType"),
                )
            )
        return libraries

    def home_resume(self, limit: int = 100) -> list[MediaItem]:
        return self._items_from(
            "GET",
            f"/Users/{urllib.parse.quote(self.config.user_id)}/Items/Resume",
            {
                "Fields": BROWSE_ITEM_FIELDS,
                "Limit": str(limit),
                "MediaTypes": "Video",
            },
            paged=False,
        )

    def home_next_up(self, limit: int = 100) -> list[MediaItem]:
        return self._items_from(
            "GET",
            "/Shows/NextUp",
            {
                "Fields": BROWSE_ITEM_FIELDS,
                "Limit": str(limit),
                "UserId": self.config.user_id,
            },
            paged=False,
        )

    def home_latest(self, limit: int = 100) -> list[MediaItem]:
        return self.items(
            recursive=True,
            limit=limit,
            sort_by="DateCreated,SortName",
            sort_order="Descending",
            include_item_types="Movie,Series,Episode,Video,Audio,MusicAlbum",
        )

    def items(
        self,
        parent_id: str | None = None,
        *,
        recursive: bool = False,
        search: str | None = None,
        limit: int | None = None,
        sort_by: str = "SortName",
        sort_order: str = "Ascending",
        include_item_types: str | None = None,
    ) -> list[MediaItem]:
        params = self._item_query_params(
            parent_id=parent_id,
            recursive=recursive,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            include_item_types=include_item_types,
        )
        if limit is not None:
            params["Limit"] = str(max(1, min(limit, MAX_PAGE_SIZE)))
        else:
            params["Limit"] = str(DEFAULT_PAGE_SIZE)
        return self._items_from(
            "GET",
            f"/Users/{urllib.parse.quote(self.config.user_id)}/Items",
            params,
            paged=False,
        )

    def item(self, item_id: str) -> MediaItem:
        data = self._request_json(
            "GET",
            f"/Users/{urllib.parse.quote(self.config.user_id)}/Items/{urllib.parse.quote(item_id)}",
            params={"Fields": ITEM_FIELDS},
        )
        return MediaItem.from_api(data)

    def similar_items(self, item_id: str, limit: int = 8) -> list[MediaItem]:
        if not item_id:
            return []
        data = self._request_json(
            "GET",
            f"/Items/{urllib.parse.quote(item_id)}/Similar",
            params={
                "Fields": BROWSE_ITEM_FIELDS,
                "Limit": str(max(1, min(limit, 20))),
                "UserId": self.config.user_id,
            },
        )
        return [MediaItem.from_api(item) for item in data.get("Items", [])]

    def items_page(
        self,
        parent_id: str | None = None,
        *,
        recursive: bool = False,
        search: str | None = None,
        start_index: int = 0,
        limit: int = DEFAULT_PAGE_SIZE,
        sort_by: str = "SortName",
        sort_order: str = "Ascending",
        include_item_types: str | None = None,
    ) -> MediaPage:
        params = self._item_query_params(
            parent_id=parent_id,
            recursive=recursive,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            include_item_types=include_item_types,
        )
        return self._items_page_from(
            "GET",
            f"/Users/{urllib.parse.quote(self.config.user_id)}/Items",
            params,
            start_index=start_index,
            limit=limit,
        )

    def _item_query_params(
        self,
        *,
        parent_id: str | None,
        recursive: bool,
        search: str | None,
        sort_by: str,
        sort_order: str,
        include_item_types: str | None,
    ) -> dict[str, str]:
        params = {
            "Fields": BROWSE_ITEM_FIELDS,
            "Recursive": str(recursive).lower(),
            "SortBy": sort_by,
            "SortOrder": sort_order,
        }
        if parent_id:
            params["ParentId"] = parent_id
        if search:
            params["SearchTerm"] = search
            params["IncludeItemTypes"] = include_item_types or SEARCH_TYPES
        elif include_item_types:
            params["IncludeItemTypes"] = include_item_types
        return params

    def children_for(self, item: MediaItem) -> list[MediaItem]:
        if item.type == "Series":
            seasons = self._items_from(
                "GET",
                f"/Shows/{urllib.parse.quote(item.id)}/Seasons",
                {"Fields": BROWSE_ITEM_FIELDS, "UserId": self.config.user_id},
                paged=False,
            )
            if seasons:
                return seasons
        if item.type == "Season":
            series_id = ""
            if item.raw:
                series_id = str(item.raw.get("SeriesId") or "")
            if series_id:
                episodes = self._items_from(
                    "GET",
                    f"/Shows/{urllib.parse.quote(series_id)}/Episodes",
                    {
                        "Fields": BROWSE_ITEM_FIELDS,
                        "SeasonId": item.id,
                        "UserId": self.config.user_id,
                    },
                    paged=False,
                )
                if episodes:
                    return episodes
        return self.items(parent_id=item.id)

    def children_page(
        self,
        item: MediaItem,
        *,
        start_index: int = 0,
        limit: int = DEFAULT_PAGE_SIZE,
    ) -> MediaPage:
        if item.type == "Series":
            page = self._items_page_from(
                "GET",
                f"/Shows/{urllib.parse.quote(item.id)}/Seasons",
                {"Fields": BROWSE_ITEM_FIELDS, "UserId": self.config.user_id},
                start_index=start_index,
                limit=limit,
            )
            if page.items or page.total:
                return page
        if item.type == "Season":
            series_id = ""
            if item.raw:
                series_id = str(item.raw.get("SeriesId") or "")
            if series_id:
                page = self._items_page_from(
                    "GET",
                    f"/Shows/{urllib.parse.quote(series_id)}/Episodes",
                    {
                        "Fields": BROWSE_ITEM_FIELDS,
                        "SeasonId": item.id,
                        "UserId": self.config.user_id,
                    },
                    start_index=start_index,
                    limit=limit,
                )
                if page.items or page.total:
                    return page
        return self.items_page(parent_id=item.id, start_index=start_index, limit=limit)

    def playback_target(self, item: MediaItem) -> PlaybackTarget:
        if not item.is_playable:
            raise JellyfinError(f"{item.name} is not playable media.")
        playback_item = item
        if item.id and not self._first_media_source_id(item):
            try:
                playback_item = self.item(item.id)
            except JellyfinError:
                playback_item = item
        media_source_id = self._first_media_source_id(playback_item)
        endpoint = "Audio" if playback_item.media_type == "Audio" or playback_item.type == "Audio" else "Videos"
        params = {
            "static": "true",
        }
        if media_source_id:
            params["mediaSourceId"] = media_source_id
        path = f"/{endpoint}/{urllib.parse.quote(playback_item.id)}/stream"
        url = self._url(path, params)
        return PlaybackTarget(
            item=playback_item,
            url=url,
            token=self.config.token,
            server_url=self.config.server_url,
            title=playback_title(playback_item),
        )

    def _first_media_source_id(self, item: MediaItem) -> str | None:
        sources = []
        if item.raw:
            sources = item.raw.get("MediaSources") or []
        if isinstance(sources, list) and sources:
            source_id = sources[0].get("Id")
            if source_id:
                return str(source_id)
        return None

    def _items_from(
        self,
        method: str,
        path: str,
        params: dict[str, str],
        *,
        paged: bool,
    ) -> list[MediaItem]:
        items: list[MediaItem] = []
        start = 0
        page_size = DEFAULT_PAGE_SIZE
        while True:
            request_params = dict(params)
            if paged:
                request_params["StartIndex"] = str(start)
                request_params["Limit"] = str(page_size)
            data = self._request_json(method, path, params=request_params)
            batch = [MediaItem.from_api(item) for item in data.get("Items", [])]
            items.extend(batch)
            if not paged:
                break
            total = _total_count(data)
            if not batch:
                break
            if total is not None and len(items) >= total:
                break
            if total is None and len(batch) < page_size:
                break
            start += len(batch)
        return items

    def _items_page_from(
        self,
        method: str,
        path: str,
        params: dict[str, str],
        *,
        start_index: int,
        limit: int,
    ) -> MediaPage:
        safe_start = max(0, start_index)
        safe_limit = max(1, min(limit, MAX_PAGE_SIZE))
        request_params = dict(params)
        request_params["StartIndex"] = str(safe_start)
        request_params["Limit"] = str(safe_limit)
        data = self._request_json(method, path, params=request_params)
        items = [MediaItem.from_api(item) for item in data.get("Items", [])]
        return MediaPage(
            items=items,
            start_index=safe_start,
            limit=safe_limit,
            total=_total_count(data),
        )

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
        authenticated: bool = True,
        raw_scalar: bool = False,
        auth_style: str = "full",
    ) -> dict[str, Any] | bool:
        body = None
        headers = {
            "Accept": "application/json",
            "User-Agent": f"jellyterm/{__version__}",
        }
        headers.update(self._authorization_headers(authenticated, style=auth_style))
        if authenticated and self.config.token:
            headers["X-MediaBrowser-Token"] = self.config.token
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self._url(path, params),
            data=body,
            headers=headers,
            method=method,
        )
        try:
            self._ensure_pinned_certificate()
            with urllib.request.urlopen(
                request,
                timeout=self.timeout,
                context=self._ssl_context,
            ) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code in {401, 403}:
                raise AuthenticationError(f"Jellyfin authentication failed ({exc.code}).") from exc
            if exc.code == 500 and path == "/Users/AuthenticateByName":
                raise AuthenticationError(
                    "Jellyfin returned 500 from password login. This is a server-side auth failure; "
                    "common causes are wrong/altered credentials, a disabled or locked user, an auth "
                    "provider/plugin failure, or an older Jellyfin bug that reports invalid credentials as 500. "
                    "Try Quick Connect next to bypass password entry and check Jellyfin server logs."
                ) from exc
            raise JellyfinError(f"Jellyfin request failed ({exc.code}) on {method} {path}.") from exc
        except urllib.error.URLError as exc:
            raise JellyfinError(f"Could not connect to Jellyfin: {exc.reason}") from exc
        except TimeoutError as exc:
            raise JellyfinError(f"Timed out connecting to Jellyfin on {method} {path}.") from exc
        except OSError as exc:
            raise JellyfinError(f"Jellyfin request failed on {method} {path}: {exc}") from exc
        if not raw:
            return {}
        try:
            decoded = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise JellyfinError("Jellyfin returned invalid JSON.") from exc
        if raw_scalar:
            return decoded
        if not isinstance(decoded, dict):
            raise JellyfinError("Jellyfin returned an unexpected response.")
        return decoded

    def _url(self, path: str, params: dict[str, str] | None = None) -> str:
        base = self.config.server_url.rstrip("/")
        encoded = urllib.parse.urlencode(params or {})
        if encoded:
            return f"{base}{path}?{encoded}"
        return f"{base}{path}"

    def _ensure_pinned_certificate(self) -> None:
        expected = normalize_fingerprint(self.config.tls_fingerprint)
        if not expected:
            return
        actual = current_certificate_fingerprint(self.config.server_url, self.timeout)
        if actual != expected:
            raise TLSFingerprintError(
                "TLS certificate fingerprint mismatch. Refusing to connect."
            )

    def _authorization_headers(self, include_token: bool, *, style: str = "full") -> dict[str, str]:
        device = device_name()
        device_id = self._device_id()
        parts = {
            "Client": "jellyterm",
            "Device": device,
            "DeviceId": device_id,
            "Version": __version__,
        }
        if include_token and self.config.token:
            parts["Token"] = self.config.token
        header = mediabrowser_header(parts)
        if style == "minimal":
            return {
                "X-Emby-Authorization": header,
            }
        if style == "login":
            return {
                "Authorization": header,
                "X-Emby-Authorization": header,
            }
        return {
            "Authorization": header,
            "X-Emby-Authorization": header,
            "X-Emby-Client": "jellyterm",
            "X-Emby-Device-Name": device,
            "X-Emby-Device-Id": device_id,
            "X-Emby-Client-Version": __version__,
        }

    def _device_id(self) -> str:
        return self.config.device_id or resolve_device_id()


def current_certificate_fingerprint(server_url: str, timeout: float = 10.0) -> str:
    parsed = urllib.parse.urlparse(server_url)
    if parsed.scheme != "https":
        raise TLSFingerprintError("Certificate pinning requires an https:// server URL.")
    if not parsed.hostname:
        raise TLSFingerprintError("Server URL does not include a hostname.")
    port = parsed.port or 443
    context = ssl._create_unverified_context()
    try:
        with socket.create_connection((parsed.hostname, port), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=parsed.hostname) as tls_sock:
                certificate = tls_sock.getpeercert(binary_form=True)
    except OSError as exc:
        raise TLSFingerprintError(f"Could not read server certificate: {exc}") from exc
    return hashlib.sha256(certificate).hexdigest()


def _total_count(data: dict[str, Any]) -> int | None:
    value = data.get("TotalRecordCount")
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def resolve_server_url(config: Config, raw_url: str, timeout: float = 4.0) -> tuple[str, list[str], bool]:
    errors: list[str] = []
    candidates = server_url_candidates(raw_url)
    if not candidates:
        raise JellyfinError("Server URL is empty.")

    for candidate in candidates:
        probe_config = replace(config, server_url=candidate, token="", user_id="")
        try:
            JellyfinClient(probe_config, timeout=timeout).public_system_info()
            return candidate, errors, True
        except JellyfinError as exc:
            errors.append(f"{candidate}: {exc}")

    fallback = candidates[-1] if "://" in raw_url and len(candidates) > 1 else candidates[0]
    return fallback, errors, False
