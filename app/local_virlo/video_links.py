"""Validate direct TikTok video links returned by the collector."""

import json
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


_VIDEO_PATH = re.compile(r"/@[A-Za-z0-9_.]+/video/([0-9]+)/?")
_PAGE_DATA = re.compile(
    rb'<script\b[^>]*\bid="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',
    re.DOTALL,
)


def validate_video_url(url: str | None, *, timeout: float = 10) -> bool | None:
    """Return True for a confirmed video, False for an invalid or missing one.

    Return None when TikTok's response or a connection error is inconclusive.
    Accept direct tiktok.com and www.tiktok.com video links.
    """
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url.strip())
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in {
        "tiktok.com", "www.tiktok.com",
    }:
        return False
    video_path = _VIDEO_PATH.fullmatch(parsed.path)
    if video_path is None:
        return False

    canonical_url = f"https://www.tiktok.com{parsed.path.rstrip('/')}"
    request = Request(canonical_url, headers={"Accept": "text/html"})
    try:
        with urlopen(request, timeout=timeout) as response:
            page_data = _PAGE_DATA.search(response.read())
    except HTTPError as error:
        with error:
            return False if error.code in {404, 410} else None
    except (OSError, HTTPException):
        return None
    if page_data is None:
        return None

    try:
        detail = json.loads(page_data[1])["__DEFAULT_SCOPE__"]["webapp.video-detail"]
        # TikTok can return HTTP 200 with this status for a missing video.
        if detail["statusCode"] == 10204:
            return False
        if detail["statusCode"] == 0:
            item = detail["itemInfo"]["itemStruct"]
            if str(item["id"]) == video_path[1] and item["video"]:
                return True
    except (KeyError, TypeError, ValueError):
        return None
    return None
