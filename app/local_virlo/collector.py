"""Fetch TikTok For You videos or keyword search results with Playwright."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from dotenv import load_dotenv
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

from local_virlo.models import VideoStats

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SESSION_PATH = PROJECT_ROOT / ".tiktok-session.json"


@asynccontextmanager
async def browser_context(playwright, browser, headed, api_key):
    """Own the browser/profile and restore sessions for either launch mode."""
    if api_key:
        try:
            from tiktok_captcha_solver import make_async_playwright_solver_context
        except ImportError as exc:
            raise RuntimeError(
                "SadCaptcha is configured but its client is unavailable. "
                "Install it with: poetry install --with captcha"
            ) from exc
        # Extensions require a persistent Chromium context. Keep its temporary
        # profile alive until close; never put the API key in our saved session.
        with TemporaryDirectory(prefix="tiktok-browser-") as profile:
            context = await make_async_playwright_solver_context(
                playwright, api_key, user_data_dir=profile,
                headless=not headed, channel="chromium", locale="en-US",
                args=[],
            )
            try:
                if SESSION_PATH.exists():
                    state = json.loads(SESSION_PATH.read_text())
                    await context.add_cookies(state.get("cookies", []))
                    origins = state.get("origins", [])
                    await context.add_init_script(
                        "(() => { const origins = " + json.dumps(origins) + "; "
                        "for (const entry of origins) { "
                        "if (entry.origin === location.origin) { "
                        "for (const item of entry.localStorage || []) "
                        "localStorage.setItem(item.name, item.value); } } })();"
                    )
                yield context
            finally:
                await close_browser(context)
    else:
        instance = await getattr(playwright, browser).launch(headless=not headed)
        try:
            context = await instance.new_context(
                locale="en-US",
                storage_state=str(SESSION_PATH) if SESSION_PATH.exists() else None,
            )
            yield context
        finally:
            await close_browser(instance)


async def close_browser(resource):
    active_error = sys.exception()
    try:
        await resource.close()
    except PlaywrightError:
        if active_error is None:
            raise


def response_videos(data, *, search=False):
    """Read video results, excluding user/hashtag cards in general search."""
    keys = ("item_list", "itemList") if search else ("itemList",)
    for key in keys:
        items = data.get(key)
        if isinstance(items, list):
            yield from (item for item in items if isinstance(item, dict))
    if search and isinstance(data.get("data"), list):
        for card in data["data"]:
            if isinstance(card, dict) and isinstance(card.get("item"), dict):
                yield card["item"]


def structured_video_data(video):
    """Return the normalized, JSON-ready data exposed by our video model."""
    data = VideoStats.from_video(video).to_dict()
    data["published_at"] = _published_at(video)
    author = video.get("author")
    if isinstance(author, dict):
        handle = author.get("uniqueId") or author.get("unique_id")
        video_id = video.get("id")
        if handle and video_id:
            data["video_url"] = (
                f"https://www.tiktok.com/@{quote(str(handle), safe='')}/video/"
                f"{quote(str(video_id), safe='')}"
            )
    return data


def _published_at(video):
    """Convert the TikTok publication timestamp to ISO 8601 in UTC."""
    value = video.get("createTime") or video.get("create_time")
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        timestamp = int(value)
        if timestamp > 0:
            return datetime.fromtimestamp(timestamp, UTC).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        pass
    return None


async def trending_videos(
    count=30, *, headed=False, timeout=120, search=None, local_captcha=False,
    on_video=None,
):
    """Collect videos and send each normalized result to ``on_video``.

    When no callback is supplied, results are written as JSON lines to stdout,
    preserving the command-line interface behavior.
    """
    load_dotenv(PROJECT_ROOT / ".env")
    token = (os.getenv("ms_token") or os.getenv("MS_TOKEN") or "").strip()
    browser = os.getenv("TIKTOK_BROWSER", "chromium").strip().lower()
    api_key = os.getenv("SADCAPTCHA_API_KEY", "").strip()
    solve_local_captcha = None
    if local_captcha:
        api_key = ""
        try:
            from local_virlo.local_captcha import solve_if_present
        except ImportError as exc:
            raise RuntimeError(
                "Install the local solver with: poetry install --with local"
            ) from exc
        solve_local_captcha = solve_if_present
    if browser not in {"chromium", "firefox", "webkit"}:
        raise ValueError("TIKTOK_BROWSER must be chromium, firefox, or webkit.")
    if api_key and browser != "chromium":
        raise ValueError("SadCaptcha requires TIKTOK_BROWSER=chromium.")
    if count < 1:
        raise ValueError("Video count must be greater than zero.")
    if timeout <= 0:
        raise ValueError("Timeout must be greater than zero.")
    if search is not None:
        search = search.strip()
        if not search:
            raise ValueError("Search term must not be empty.")

    videos = asyncio.Queue()
    seen = set()
    received = 0
    search_exhausted = False
    target_url = (
        "https://www.tiktok.com/search/video?" + urlencode({"q": search})
        if search else "https://www.tiktok.com/foryou"
    )

    async def collect_response(response):
        nonlocal search_exhausted
        url = urlsplit(response.url)
        paths = {
            "/api/search/item/full/", "/api/search/general/full/"
        } if search else {
            "/api/recommend/item_list/", "/api/preload/item_list/"
        }
        if url.hostname != "www.tiktok.com" or url.path not in paths:
            return
        if search and parse_qs(url.query).get("keyword") != [search]:
            return
        try:
            data = await response.json()
        except (ValueError, PlaywrightError):
            return
        if not isinstance(data, dict):
            return
        for video in response_videos(data, search=bool(search)):
            if not video.get("id"):
                continue
            video_id = str(video["id"])
            if video_id not in seen:
                seen.add(video_id)
                videos.put_nowait(video)
        if search and "has_more" in data and data.get("status_code", 0) == 0:
            search_exhausted = data["has_more"] in (False, 0, "0")

    try:
        async with asyncio.timeout(timeout), async_playwright() as playwright:
            async with browser_context(playwright, browser, headed, api_key) as context:
                try:
                    if token and not SESSION_PATH.exists():
                        await context.add_cookies([{
                            "name": "msToken", "value": token,
                            "domain": ".tiktok.com", "path": "/", "secure": True,
                        }])
                    page = await context.new_page()
                    page.on("response", collect_response)
                    await page.goto(target_url, wait_until="domcontentloaded")
                    while received < count:
                        try:
                            video = await asyncio.wait_for(videos.get(), timeout=1)
                        except TimeoutError:
                            if solve_local_captcha and await solve_local_captcha(page):
                                print("Local CAPTCHA solved.", file=sys.stderr)
                                continue
                            if not headed and await page.get_by_text(
                                "When's your birthday?", exact=True
                            ).is_visible():
                                raise RuntimeError(
                                    f"TikTok requires a birthday/login prompt after {received} videos. "
                                    "Run with --headed --timeout 300 and complete the prompt "
                                    "in the browser. The session will be saved for future runs."
                                )
                            # These are optional prompts offered by the public feed.
                            for prompt in (
                                page.get_by_text("Skip", exact=True).first,
                                page.get_by_role("button", name="Got it", exact=True).first,
                            ):
                                try:
                                    if await prompt.is_visible():
                                        await prompt.click(timeout=1500)
                                except PlaywrightTimeoutError:
                                    pass  # The page can replace a prompt while it is clicked.
                            if search:
                                if search_exhausted:
                                    raise RuntimeError(
                                        f"Search results ended: received {received} of {count} videos. "
                                        "Try a broader keyword or a smaller --count."
                                    )
                                await page.mouse.wheel(0, 1500)
                                continue
                            next_video = page.get_by_role(
                                "button", name="Go to next video", exact=True
                            )
                            try:
                                if await next_video.is_visible() and await next_video.is_enabled():
                                    await next_video.click(timeout=1500)
                            except PlaywrightTimeoutError:
                                pass  # A newly opened prompt is dismissed on the next pass.
                            continue
                        data = structured_video_data(video)
                        if on_video is None:
                            print(json.dumps(data, ensure_ascii=False), flush=True)
                        else:
                            on_video(data)
                        received += 1
                finally:
                    try:
                        # Ctrl+C/timeout may already have closed the browser transport.
                        if headed and "context" in locals() and not asyncio.current_task().cancelling():
                            state = await context.storage_state()
                            descriptor = os.open(SESSION_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                            with os.fdopen(descriptor, "w") as state_file:
                                os.fchmod(state_file.fileno(), 0o600)
                                json.dump(state, state_file)
                    except PlaywrightError:
                        print("Warning: could not save the browser session.", file=sys.stderr)
    except TimeoutError as exc:
        raise RuntimeError(
            f"Timed out after {timeout:g}s: received {received} of {count} videos. "
            "Run with --headed to inspect any TikTok prompts or access restrictions."
        ) from exc
