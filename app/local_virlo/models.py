"""Typed models for data returned by TikTok."""

from dataclasses import asdict, dataclass
from typing import Mapping


@dataclass(frozen=True, slots=True)
class VideoStats:
    """Normalized engagement counters for one TikTok video."""

    play_count: int = 0
    like_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    favorite_count: int = 0

    @classmethod
    def from_dict(cls, stats: Mapping[str, object]) -> "VideoStats":
        """Create stats from TikTok's camelCase response fields."""
        if not isinstance(stats, Mapping):
            raise TypeError("stats must be a mapping.")
        return cls(
            play_count=_count(stats, "playCount"),
            like_count=_count(stats, "diggCount"),
            comment_count=_count(stats, "commentCount"),
            share_count=_count(stats, "shareCount"),
            favorite_count=_count(stats, "collectCount"),
        )

    @classmethod
    def from_video(cls, video: Mapping[str, object]) -> "VideoStats":
        """Read the ``stats`` (or ``statsV2``) object from a video response."""
        if not isinstance(video, Mapping):
            raise TypeError("video must be a mapping.")
        stats = video.get("stats")
        if not isinstance(stats, Mapping):
            stats = video.get("statsV2")
        if not isinstance(stats, Mapping):
            return cls()
        return cls.from_dict(stats)

    def to_dict(self) -> dict[str, int]:
        """Return a JSON-ready dictionary with normalized snake_case names."""
        return asdict(self)


def _count(stats: Mapping[str, object], key: str) -> int:
    value = stats.get(key, 0)
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise ValueError(f"{key} must be a non-negative integer.")
    try:
        count = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a non-negative integer.") from exc
    if count < 0:
        raise ValueError(f"{key} must be a non-negative integer.")
    return count
