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
    official_rating: str | None = None
    community_rating: float | None = None
    critic_rating: float | None = None
    premiere_date: str | None = None
    end_date: str | None = None
    series_name: str | None = None
    season_name: str | None = None
    album: str | None = None
    album_artist: str | None = None
    artists: tuple[str, ...] = ()
    genres: tuple[str, ...] = ()
    studios: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    people: tuple[dict[str, Any], ...] = ()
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
            official_rating=data.get("OfficialRating"),
            community_rating=_optional_float(data.get("CommunityRating")),
            critic_rating=_optional_float(data.get("CriticRating")),
            premiere_date=data.get("PremiereDate"),
            end_date=data.get("EndDate"),
            series_name=data.get("SeriesName"),
            season_name=data.get("SeasonName"),
            album=data.get("Album"),
            album_artist=data.get("AlbumArtist"),
            artists=_string_tuple(data.get("Artists")) or _name_tuple(data.get("ArtistItems")),
            genres=_string_tuple(data.get("Genres")),
            studios=_name_tuple(data.get("Studios")),
            tags=_string_tuple(data.get("Tags")),
            people=_dict_tuple(data.get("People")),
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


def _string_tuple(values: Any) -> tuple[str, ...]:
    if not isinstance(values, list):
        return ()
    return tuple(str(value) for value in values if value)


def _name_tuple(values: Any) -> tuple[str, ...]:
    if not isinstance(values, list):
        return ()
    names: list[str] = []
    for value in values:
        if isinstance(value, dict):
            name = value.get("Name")
            if name:
                names.append(str(name))
        elif value:
            names.append(str(value))
    return tuple(names)


def _dict_tuple(values: Any) -> tuple[dict[str, Any], ...]:
    if not isinstance(values, list):
        return ()
    return tuple(value for value in values if isinstance(value, dict))


def _optional_float(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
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
