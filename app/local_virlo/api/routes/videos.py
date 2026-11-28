from typing import Annotated

from fastapi import APIRouter, Query, Request

from local_virlo.api.dependencies import CollectorDependency
from local_virlo.api.schemas import VideoListResponse

router = APIRouter(prefix="/videos", tags=["videos"])


def _response(videos) -> VideoListResponse:
    return VideoListResponse(count=len(videos), videos=videos)


@router.get("/trending", response_model=VideoListResponse, summary="Collect For You videos")
async def trending(
    request: Request,
    collector: CollectorDependency,
    count: Annotated[int, Query(ge=1)] = 30,
    timeout: Annotated[float | None, Query(gt=0)] = None,
) -> VideoListResponse:
    max_count = request.app.state.settings.max_video_count
    if count > max_count:
        from fastapi import HTTPException
        raise HTTPException(422, detail=f"count must be at most {max_count}")
    return _response(await collector.collect(count=count, timeout=timeout))


@router.get("/search", response_model=VideoListResponse, summary="Search videos by niche")
async def search(
    request: Request,
    collector: CollectorDependency,
    query: Annotated[str, Query(min_length=1, max_length=200)],
    count: Annotated[int, Query(ge=1)] = 30,
    timeout: Annotated[float | None, Query(gt=0)] = None,
) -> VideoListResponse:
    max_count = request.app.state.settings.max_video_count
    if count > max_count:
        from fastapi import HTTPException
        raise HTTPException(422, detail=f"count must be at most {max_count}")
    query = query.strip()
    if not query:
        from fastapi import HTTPException
        raise HTTPException(422, detail="query must not be blank")
    videos = await collector.collect(count=count, search=query, timeout=timeout)
    return _response(videos)
