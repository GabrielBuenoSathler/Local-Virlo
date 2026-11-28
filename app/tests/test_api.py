"""Offline tests for the FastAPI layer."""

import json
import unittest
from unittest.mock import AsyncMock
from unittest.mock import patch
from urllib.parse import urlencode

from local_virlo.api.application import create_app
from local_virlo.api.config import Settings


VIDEO = {
    "play_count": 10,
    "like_count": 2,
    "comment_count": 1,
    "share_count": 0,
    "favorite_count": 3,
    "video_url": "https://www.tiktok.com/@example/video/1",
    "published_at": "2023-11-14T22:13:20Z",
}


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = create_app(Settings(max_video_count=50))
        self.collector = AsyncMock()
        self.app.state.video_collector = self.collector

    async def get(self, path, params=None):
        messages = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        await self.app(
            {
                "type": "http",
                "method": "GET",
                "scheme": "http",
                "path": path,
                "query_string": urlencode(params or {}).encode(),
                "headers": [],
            },
            receive,
            send,
        )
        response_start, *body_messages = messages
        body = b"".join(message.get("body", b"") for message in body_messages)
        return response_start["status"], json.loads(body)

    async def test_health(self):
        status, body = await self.get("/health")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"status": "ok"})

    async def test_trending_videos(self):
        self.collector.collect.return_value = [VIDEO]
        status, body = await self.get("/api/v1/videos/trending", params={"count": 1})
        self.assertEqual(status, 200)
        self.assertEqual(body, {"count": 1, "videos": [VIDEO]})
        self.collector.collect.assert_awaited_once_with(count=1, timeout=None)

    async def test_search_videos(self):
        video = {**VIDEO, "published_at": None}
        self.collector.collect.return_value = [video]
        status, body = await self.get(
            "/api/v1/videos/search", params={"query": "pecuária", "count": 1},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body, {"count": 1, "videos": [video]})
        self.collector.collect.assert_awaited_once_with(
            count=1, search="pecuária", timeout=None,
        )

    async def test_rejects_count_over_configured_limit(self):
        status, body = await self.get("/api/v1/videos/trending", params={"count": 51})
        self.assertEqual(status, 422)
        self.collector.collect.assert_not_awaited()

    async def test_collector_error_becomes_bad_gateway(self):
        self.collector.collect.side_effect = RuntimeError("TikTok unavailable")
        status, body = await self.get("/api/v1/videos/trending", params={"count": 1})
        self.assertEqual(status, 502)
        self.assertEqual(body, {"detail": "TikTok unavailable"})

    async def test_collector_error_does_not_expose_secrets(self):
        with patch.dict("os.environ", {"ms_token": "private-token"}):
            self.collector.collect.side_effect = RuntimeError("failure: private-token\ntrace")
            status, body = await self.get("/api/v1/videos/trending", params={"count": 1})
        self.assertEqual(status, 502)
        self.assertEqual(body, {"detail": "failure: [REDACTED]"})


if __name__ == "__main__":
    unittest.main()
