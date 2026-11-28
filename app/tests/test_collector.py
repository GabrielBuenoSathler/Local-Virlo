"""Offline checks for response filtering, pagination, and browser cleanup."""

import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
from types import ModuleType
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error as PlaywrightError

from local_virlo import cli, collector


EMPTY_STATS = {
    "play_count": 0,
    "like_count": 0,
    "comment_count": 0,
    "share_count": 0,
    "favorite_count": 0,
    "published_at": None,
}


class CollectorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        environment = patch.dict(os.environ, {
            "SADCAPTCHA_API_KEY": "", "TIKTOK_BROWSER": "chromium",
            "ms_token": "", "MS_TOKEN": "",
        })
        environment.start()
        self.addCleanup(environment.stop)
        dotenv = patch.object(collector, "load_dotenv")
        dotenv.start()
        self.addCleanup(dotenv.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        session = patch.object(collector, "SESSION_PATH", Path(self.temp.name) / "session.json")
        session.start()
        self.addCleanup(session.stop)
        self.page = MagicMock()
        self.page.goto = AsyncMock()
        self.page.mouse.wheel = AsyncMock()
        locator = MagicMock()
        locator.first = locator
        locator.is_visible = AsyncMock(return_value=False)
        self.page.get_by_text.return_value = locator
        self.page.get_by_role.return_value = locator
        self.context = MagicMock()
        self.context.new_page = AsyncMock(return_value=self.page)
        self.context.add_cookies = AsyncMock()
        self.context.storage_state = AsyncMock(return_value={"cookies": [], "origins": []})
        self.context.add_init_script = AsyncMock()
        self.context.close = AsyncMock()
        self.browser = MagicMock()
        self.browser.new_context = AsyncMock(return_value=self.context)
        self.browser.close = AsyncMock()
        playwright = self.playwright = MagicMock()
        for name in ("chromium", "firefox", "webkit"):
            getattr(playwright, name).launch = AsyncMock(return_value=self.browser)
        manager = MagicMock()
        manager.__aenter__ = AsyncMock(return_value=playwright)
        manager.__aexit__ = AsyncMock(return_value=False)
        factory = patch.object(collector, "async_playwright", return_value=manager)
        factory.start()
        self.addCleanup(factory.stop)

    def enable_solver(self):
        os.environ["SADCAPTCHA_API_KEY"] = "test-key"
        module = ModuleType("tiktok_captcha_solver")
        module.make_async_playwright_solver_context = AsyncMock(return_value=self.context)
        modules = patch.dict("sys.modules", {"tiktok_captcha_solver": module})
        modules.start()
        self.addCleanup(modules.stop)
        return module.make_async_playwright_solver_context

    async def test_local_solver_resumes_collection_without_service_key(self):
        os.environ["SADCAPTCHA_API_KEY"] = "unused-service-key"
        module = ModuleType("local_captcha")
        async def solve(page):
            self.assertIs(page, self.page)
            await self.emit("/api/preload/item_list/", {"itemList": [{"id": "after-captcha"}]})
            return True
        module.solve_if_present = AsyncMock(side_effect=solve)
        with patch.dict("sys.modules", {
            "local_virlo.local_captcha": module, "tiktok_captcha_solver": None,
        }):
            with redirect_stderr(io.StringIO()):
                self.assertEqual(await self.collect(1, local_captcha=True), [EMPTY_STATS])
        module.solve_if_present.assert_awaited_once_with(self.page)
        self.playwright.chromium.launch.assert_awaited_once()

    async def test_solver_restores_session_and_removes_temporary_profile(self):
        factory = self.enable_solver()
        state = {
            "cookies": [{"name": "session", "value": "saved", "domain": ".tiktok.com", "path": "/"}],
            "origins": [{"origin": "https://www.tiktok.com", "localStorage": [{"name": "test", "value": "saved"}]}],
        }
        collector.SESSION_PATH.write_text(json.dumps(state))
        async def navigate(*args, **kwargs):
            self.assertTrue(Path(factory.call_args.kwargs["user_data_dir"]).is_dir())
            await self.emit("/api/preload/item_list/", {"itemList": [{"id": "1"}]})
        self.page.goto.side_effect = navigate
        self.assertEqual(await self.collect(1), [EMPTY_STATS])
        self.context.add_cookies.assert_awaited_once_with(state["cookies"])
        script = self.context.add_init_script.call_args.args[0]
        self.assertIn(json.dumps(state["origins"]), script)
        self.assertIn("entry.origin === location.origin", script)
        self.assertEqual(factory.call_args.args, (self.playwright, "test-key"))
        self.assertEqual(factory.call_args.kwargs["channel"], "chromium")
        self.assertTrue(factory.call_args.kwargs["headless"])
        self.assertFalse(Path(factory.call_args.kwargs["user_data_dir"]).exists())
        self.context.close.assert_awaited_once()
        self.playwright.chromium.launch.assert_not_awaited()

    async def test_solver_seeds_token_and_saves_headed_session(self):
        factory = self.enable_solver()
        os.environ["ms_token"] = "test-token"
        async def navigate(*args, **kwargs):
            await self.emit("/api/preload/item_list/", {"itemList": [{"id": "1"}]})
        self.page.goto.side_effect = navigate
        await self.collect(1, headed=True)
        self.assertFalse(factory.call_args.kwargs["headless"])
        self.assertEqual(self.context.add_cookies.call_args.args[0][0]["value"], "test-token")
        self.assertEqual(collector.SESSION_PATH.stat().st_mode & 0o777, 0o600)

    async def test_solver_cancellation_closes_context_without_masking_error(self):
        factory = self.enable_solver()
        self.context.close.side_effect = PlaywrightError("Transport already closed")
        entered = asyncio.Event()
        async def navigate(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()
        self.page.goto.side_effect = navigate
        task = asyncio.create_task(collector.trending_videos(1, headed=True))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.context.storage_state.assert_not_awaited()
        self.context.close.assert_awaited_once()
        self.assertFalse(Path(factory.call_args.kwargs["user_data_dir"]).exists())

    async def test_solver_rejects_incompatible_browser(self):
        factory = self.enable_solver()
        os.environ["TIKTOK_BROWSER"] = "firefox"
        with self.assertRaisesRegex(ValueError, "requires TIKTOK_BROWSER=chromium"):
            await self.collect(1)
        factory.assert_not_awaited()

    async def test_solver_missing_dependency_has_install_instructions(self):
        os.environ["SADCAPTCHA_API_KEY"] = "test-key"
        with patch.dict("sys.modules", {"tiktok_captcha_solver": None}):
            with self.assertRaisesRegex(RuntimeError, "poetry install --with captcha"):
                await self.collect(1)

    def test_cli_redacts_solver_key(self):
        os.environ["SADCAPTCHA_API_KEY"] = "secret-key"
        output = io.StringIO()
        with patch("sys.argv", ["main.py"]), patch.object(cli.asyncio, "run") as run:
            def fail(coroutine):
                coroutine.close()
                raise RuntimeError("Request failed for secret-key")
            run.side_effect = fail
            with redirect_stderr(output):
                self.assertEqual(cli.main(), 1)
        self.assertNotIn("secret-key", output.getvalue())
        self.assertIn("[REDACTED]", output.getvalue())

    async def emit(self, path, data, keyword=None, host="www.tiktok.com"):
        query = "" if keyword is None else "?" + collector.urlencode({"keyword": keyword})
        response = MagicMock()
        response.url = f"https://{host}{path}{query}"
        response.json = AsyncMock(return_value=data)
        callback = self.page.on.call_args.args[1]
        await callback(response)

    async def collect(self, count, **kwargs):
        output = io.StringIO()
        with redirect_stdout(output):
            await collector.trending_videos(count, timeout=5, **kwargs)
        return [json.loads(line) for line in output.getvalue().splitlines()]

    async def test_callback_receives_video_without_writing_stdout(self):
        async def navigate(*args, **kwargs):
            await self.emit("/api/preload/item_list/", {"itemList": [{"id": "1"}]})
        self.page.goto.side_effect = navigate
        videos = []
        output = io.StringIO()
        with redirect_stdout(output):
            await collector.trending_videos(1, timeout=5, on_video=videos.append)
        self.assertEqual(videos, [EMPTY_STATS])
        self.assertEqual(output.getvalue(), "")

    async def test_search_filters_unrelated_responses_and_deduplicates(self):
        async def navigate(*args, **kwargs):
            await self.emit("/api/recommend/item_list/", {"itemList": [{"id": "feed"}]})
            await self.emit("/api/search/item/full/", {"item_list": [{"id": "other"}]}, "outro")
            await self.emit("/api/search/item/full/", {"item_list": [{"id": "fake"}]}, "pecuária", host="example.com")
            await self.emit("/api/search/item/full/", {
                "item_list": [
                    {"id": "1", "createTime": "1700000000"},
                    {"id": "1"},
                    {"id": "2", "createTime": "invalid"},
                ],
            }, "pecuária")
        self.page.goto.side_effect = navigate
        self.assertEqual(await self.collect(2, search=" pecuária "), [
            {**EMPTY_STATS, "published_at": "2023-11-14T22:13:20Z"},
            EMPTY_STATS,
        ])
        url = self.page.goto.call_args.args[0]
        self.assertEqual(urlsplit(url).path, "/search/video")
        self.assertEqual(parse_qs(urlsplit(url).query), {"q": ["pecuária"]})

    async def test_search_scrolls_for_next_page_and_ignores_user_cards(self):
        async def navigate(*args, **kwargs):
            await self.emit("/api/search/general/full/", {
                "data": [{"user": {"id": "user"}}, {"item": {"id": "1"}}], "has_more": 1,
            }, "#agro")
        async def scroll(*args):
            await self.emit("/api/search/item/full/", {
                "item_list": [{"id": "2"}], "has_more": 0,
            }, "#agro")
        self.page.goto.side_effect = navigate
        self.page.mouse.wheel.side_effect = scroll
        self.assertEqual(await self.collect(2, search="#agro"), [EMPTY_STATS, EMPTY_STATS])
        self.page.mouse.wheel.assert_awaited_once()

    async def test_search_exhaustion_reports_partial_count(self):
        async def navigate(*args, **kwargs):
            await self.emit("/api/search/item/full/", {
                "item_list": [{"id": "1"}], "has_more": 0,
            }, "agro")
        self.page.goto.side_effect = navigate
        with self.assertRaisesRegex(RuntimeError, "received 1 of 2"):
            await self.collect(2, search="agro")

    async def test_feed_mode_still_excludes_search(self):
        async def navigate(*args, **kwargs):
            await self.emit("/api/search/item/full/", {"item_list": [{"id": "search"}]}, "agro")
            await self.emit("/api/preload/item_list/", {
                "itemList": [{"id": "feed", "createTime": 1700000000}],
            })
        self.page.goto.side_effect = navigate
        self.assertEqual(await self.collect(1), [
            {**EMPTY_STATS, "published_at": "2023-11-14T22:13:20Z"},
        ])
        self.assertEqual(self.page.goto.call_args.args[0], "https://www.tiktok.com/foryou")

    async def test_cancellation_does_not_save_or_mask_original_error(self):
        self.browser.close.side_effect = PlaywrightError("Transport already closed")
        # Use a real cancelled task, as asyncio.run does on Ctrl+C.
        entered = asyncio.Event()
        async def navigate(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()
        self.page.goto.side_effect = navigate
        task = asyncio.create_task(collector.trending_videos(1, headed=True, search="agro"))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.context.storage_state.assert_not_awaited()
        self.browser.close.assert_awaited_once()

    async def test_headed_success_saves_session(self):
        async def navigate(*args, **kwargs):
            await self.emit("/api/search/item/full/", {"item_list": [{"id": "1"}]}, "agro")
        self.page.goto.side_effect = navigate
        await self.collect(1, headed=True, search="agro")
        self.assertEqual(json.loads(collector.SESSION_PATH.read_text()), {"cookies": [], "origins": []})
        self.assertEqual(collector.SESSION_PATH.stat().st_mode & 0o777, 0o600)

    async def test_empty_keyword_rejected_before_browser_launch(self):
        with self.assertRaisesRegex(ValueError, "must not be empty"):
            await self.collect(1, search="  ")
        self.browser.new_context.assert_not_awaited()

    def test_malformed_and_mixed_cards_are_ignored(self):
        self.assertEqual(list(collector.response_videos({
            "item_list": "invalid", "data": [None, {"user": {}}, {"item": None}, {"item": {"id": "1"}}],
        }, search=True)), [{"id": "1"}])

    def test_video_output_uses_normalized_model_data(self):
        self.assertEqual(collector.structured_video_data({
            "id": "7412345678901234567",
            "create_time": 1700000000,
            "author": {"uniqueId": "farm.example"},
            "statsV2": {
                "playCount": "1200",
                "diggCount": "80",
                "commentCount": "9",
                "shareCount": "4",
                "collectCount": "12",
            },
        }), {
            "play_count": 1200,
            "like_count": 80,
            "comment_count": 9,
            "share_count": 4,
            "favorite_count": 12,
            "published_at": "2023-11-14T22:13:20Z",
            "video_url": "https://www.tiktok.com/@farm.example/video/7412345678901234567",
        })

    def test_video_output_omits_url_when_author_is_unavailable(self):
        self.assertEqual(collector.structured_video_data({"id": "1"}), EMPTY_STATS)


if __name__ == "__main__":
    unittest.main()
