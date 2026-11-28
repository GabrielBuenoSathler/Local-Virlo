"""Public request and response models."""

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class VideoResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    play_count: int = Field(ge=0)
    like_count: int = Field(ge=0)
    comment_count: int = Field(ge=0)
    share_count: int = Field(ge=0)
    favorite_count: int = Field(ge=0)
    video_url: str | None = None
    published_at: AwareDatetime | None = Field(
        default=None, description="Video publication date and time in UTC.",
    )


class VideoListResponse(BaseModel):
    count: int = Field(ge=0)
    videos: list[VideoResponse]


class HealthResponse(BaseModel):
    status: str
