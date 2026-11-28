"""Fetch TikTok For You videos or keyword search results with Playwright."""

import argparse
import asyncio
import os
import sys

from playwright.async_api import Error as PlaywrightError

from .collector import trending_videos


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=30, help="Number of videos (default: 30)")
    parser.add_argument("--search", metavar="KEYWORD", help="Search videos about a keyword instead of the For You feed")
    parser.add_argument("--headed", action="store_true", help="Show the browser window")
    parser.add_argument("--local-captcha", action="store_true", help="Solve slider CAPTCHA locally with OpenCV (no solver API)")
    parser.add_argument("--timeout", type=float, default=120, help="Overall timeout in seconds (default: 120)")
    args = parser.parse_args()
    try:
        asyncio.run(trending_videos(
            args.count, headed=args.headed, timeout=args.timeout, search=args.search,
            local_captcha=args.local_captcha,
        ))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        # Browser errors can contain URLs; never echo a configured token.
        message = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        for key in ("ms_token", "MS_TOKEN", "SADCAPTCHA_API_KEY"):
            token = os.getenv(key)
            if token:
                message = message.replace(token, "[REDACTED]")
        print(f"Error: {message}", file=sys.stderr)
        if isinstance(exc, PlaywrightError):
            if "Executable doesn't exist" in str(exc):
                print(
                    "Install the browser with: poetry run playwright install "
                    + os.getenv("TIKTOK_BROWSER", "chromium"),
                    file=sys.stderr,
                )
            else:
                print(
                    "Check that this environment allows browser processes and access "
                    "to https://www.tiktok.com. Use --headed to inspect the browser "
                    "when a display is available.",
                    file=sys.stderr,
                )
        return 1
    return 0
