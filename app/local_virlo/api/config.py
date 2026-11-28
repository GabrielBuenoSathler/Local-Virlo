"""API configuration loaded from environment variables."""

from dataclasses import dataclass
import os


@dataclass(frozen=True, slots=True)
class Settings:
    app_name: str = "TikTok Video API"
    app_version: str = "1.0.0"
    api_prefix: str = "/api/v1"
    default_timeout: float = 120.0
    max_video_count: int = 100
    local_captcha: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            default_timeout=float(os.getenv("API_DEFAULT_TIMEOUT", "120")),
            max_video_count=int(os.getenv("API_MAX_VIDEO_COUNT", "100")),
            local_captcha=os.getenv("API_LOCAL_CAPTCHA", "false").lower()
            in {"1", "true", "yes", "on"},
        )
