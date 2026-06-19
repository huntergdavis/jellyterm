from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace
from typing import Any


TICKS_PER_SECOND = 10_000_000


@dataclass(frozen=True)
class Library:
    id: str
    name: str
    collection_type: str | None = None
    virtual: str | None = None


@dataclass(frozen=True)
class MediaItem:
    id: str
    name: str
    type: str
    media_type: str | None = None
    collection_type: str | None = None
    overview: str | None = None
    production_year: int | None = None
    runtime_ticks: int | None = None
    series_name: str | None = None
    season_name: str | None = None
    parent_index_number: int | None = None
    index_number: int | None = None
    child_count: int | None = None
    recursive_item_count: int | None = None
    is_folder: bool = False
    container: str | None = None
    user_data: dict[str, Any] | None = None
    raw: dict[str, Any] | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "MediaItem":
        return cls(
            id=str(data.get("Id", "")),
            name=str(data.get("Name") or "Untitled"),
            type=str(data.get("Type") or "Unknown"),
            media_type=data.get("MediaType"),
            collection_type=data.get("CollectionType"),
            overview=data.get("Overview"),
            production_year=data.get("ProductionYear"),
            runtime_ticks=data.get("RunTimeTicks"),
            series_name=data.get("SeriesName"),
            season_name=data.get("SeasonName"),
            parent_index_number=data.get("ParentIndexNumber"),
            index_number=data.get("IndexNumber"),
            child_count=data.get("ChildCount"),
            recursive_item_count=data.get("RecursiveItemCount"),
            is_folder=bool(data.get("IsFolder", False)),
            container=data.get("Container"),
            user_data=data.get("UserData"),
            raw=data,
        )

    @property
    def is_playable(self) -> bool:
        if self.media_type in {"Video", "Audio"}:
            return True
        return self.type in {
            "Audio",
            "Episode",
            "Movie",
            "MusicVideo",
            "Video",
        }

    @property
    def is_container(self) -> bool:
        if self.is_folder:
            return True
        return self.type in {
            "AggregateFolder",
            "BoxSet",
            "CollectionFolder",
            "Folder",
            "ManualPlaylistsFolder",
            "MusicAlbum",
            "MusicArtist",
            "PhotoAlbum",
            "Playlist",
            "Season",
            "Series",
        }

    @property
    def season_episode(self) -> str | None:
        if self.parent_index_number is None and self.index_number is None:
            return None
        season = self.parent_index_number or 0
        episode = self.index_number or 0
        return f"S{season:02}E{episode:02}"

    @property
    def played_percent(self) -> int | None:
        if not self.user_data:
            return None
        value = self.user_data.get("PlayedPercentage")
        if isinstance(value, (int, float)):
            return max(0, min(100, int(value)))
        return None


@dataclass(frozen=True)
class MediaPage:
    items: list[MediaItem]
    start_index: int
    limit: int
    total: int | None = None

    @property
    def next_start(self) -> int:
        return self.start_index + len(self.items)

    @property
    def has_more(self) -> bool:
        if not self.items:
            return False
        if self.total is None:
            return len(self.items) >= self.limit
        return self.next_start < self.total


@dataclass(frozen=True)
class PlaybackTarget:
    item: MediaItem
    url: str
    token: str
    server_url: str
    title: str

    def with_url(self, url: str, token: str = "") -> "PlaybackTarget":
        return replace(self, url=url, token=token)


@dataclass(frozen=True)
class QuickConnectSession:
    code: str
    secret: str
    authenticated: bool = False

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> "QuickConnectSession":
        return cls(
            code=str(data.get("Code") or ""),
            secret=str(data.get("Secret") or ""),
            authenticated=bool(data.get("Authenticated", False)),
        )
