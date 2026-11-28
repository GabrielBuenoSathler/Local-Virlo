"""FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Request

from local_virlo.api.services import VideoCollector


async def get_video_collector(request: Request) -> VideoCollector:
    return request.app.state.video_collector


CollectorDependency = Annotated[VideoCollector, Depends(get_video_collector)]
