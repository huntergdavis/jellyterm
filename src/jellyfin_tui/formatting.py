from __future__ import annotations

import re
import textwrap
from html import unescape

from .models import TICKS_PER_SECOND, MediaItem


TAG_RE = re.compile(r"<[^>]+>")


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    return TAG_RE.sub("", unescape(value)).strip()


def runtime_label(ticks: int | None) -> str:
    if not ticks:
        return ""
    seconds = ticks // TICKS_PER_SECOND
    minutes = seconds // 60
    hours, mins = divmod(minutes, 60)
    if hours:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def item_title(item: MediaItem) -> str:
    prefix = ""
    if item.type == "Episode" and item.season_episode:
        prefix = f"{item.season_episode} "
    if item.production_year and item.type in {"Movie", "Series"}:
        return f"{prefix}{item.name} ({item.production_year})"
    return f"{prefix}{item.name}"


def item_subtitle(item: MediaItem) -> str:
    parts: list[str] = []
    if item.type:
        parts.append(item.type)
    duration = runtime_label(item.runtime_ticks)
    if duration:
        parts.append(duration)
    if item.played_percent:
        parts.append(f"{item.played_percent}% watched")
    if item.recursive_item_count:
        parts.append(f"{item.recursive_item_count} items")
    elif item.child_count:
        parts.append(f"{item.child_count} items")
    return " | ".join(parts)


def playback_title(item: MediaItem) -> str:
    if item.type == "Episode" and item.series_name:
        episode = f" - {item.season_episode}" if item.season_episode else ""
        return f"{item.series_name}{episode} - {item.name}"
    return item_title(item)


def wrap_lines(text: str, width: int, max_lines: int | None = None) -> list[str]:
    if width < 4:
        return []
    lines: list[str] = []
    for paragraph in clean_text(text).splitlines() or [""]:
        wrapped = textwrap.wrap(paragraph, width=width) or [""]
        lines.extend(wrapped)
        if max_lines is not None and len(lines) >= max_lines:
            return lines[:max_lines]
    return lines[:max_lines] if max_lines is not None else lines
