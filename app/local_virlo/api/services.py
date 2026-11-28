"""Application services that isolate HTTP routes from browser automation."""

from collections.abc import Mapping

from local_virlo.api.config import Settings
from local_virlo.collector import trending_videos


class VideoCollector:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def collect(
        self, *, count: int, search: str | None = None, timeout: float | None = None,
    ) -> list[Mapping[str, object]]:
        videos: list[Mapping[str, object]] = []
        await trending_videos(
            count=count,
            search=search,
            timeout=timeout or self._settings.default_timeout,
            local_captcha=self._settings.local_captcha,
            on_video=videos.append,
        )
        return videos
