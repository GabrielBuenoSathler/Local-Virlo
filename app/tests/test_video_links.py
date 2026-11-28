"""Offline tests for TikTok video link validation."""

import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from local_virlo.video_links import validate_video_url


VIDEO_ID = "7672310064866250004"
VIDEO_URL = f"https://www.tiktok.com/@fbfragrances/video/{VIDEO_ID}"


def video_page(detail):
    data = {"__DEFAULT_SCOPE__": {"webapp.video-detail": detail}}
    return io.BytesIO(
        b'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">'
        + json.dumps(data).encode()
        + b"</script>"
    )


class VideoLinkTests(unittest.TestCase):
    @patch("local_virlo.video_links.urlopen")
    def test_rejects_invalid_links_before_network_access(self, open_url):
        for url in (
            None,
            "https://www.tiktok.com/@fbfragrances",
            "https://www.tiktok.com/@fbfragrances/photo/123",
            "https://www.tiktok.com.evil.test/@fbfragrances/video/123",
            "https://[invalid",
        ):
            with self.subTest(url=url):
                self.assertIs(validate_video_url(url), False)
        open_url.assert_not_called()

    @patch("local_virlo.video_links.urlopen")
    def test_confirms_requested_video_and_strips_tracking(self, open_url):
        open_url.return_value = video_page({
            "statusCode": 0,
            "itemInfo": {"itemStruct": {"id": VIDEO_ID, "video": {"duration": 12}}},
        })

        self.assertIs(validate_video_url(VIDEO_URL + "/?share=1#video", timeout=3), True)
        self.assertEqual(open_url.call_args.args[0].full_url, VIDEO_URL)
        self.assertEqual(open_url.call_args.kwargs["timeout"], 3)

    @patch("local_virlo.video_links.urlopen")
    def test_missing_video_in_successful_http_response(self, open_url):
        open_url.return_value = video_page({"statusCode": 10204})
        self.assertIs(validate_video_url(VIDEO_URL), False)

    @patch("local_virlo.video_links.urlopen")
    def test_unexpected_page_is_inconclusive(self, open_url):
        open_url.return_value = io.BytesIO(b"<html>Verify to continue</html>")
        self.assertIsNone(validate_video_url(VIDEO_URL))

    @patch("local_virlo.video_links.urlopen")
    def test_timeout_and_rate_limit_are_inconclusive(self, open_url):
        for error in (TimeoutError(), HTTPError(VIDEO_URL, 429, "Rate limited", {}, None)):
            with self.subTest(error=error):
                open_url.side_effect = error
                self.assertIsNone(validate_video_url(VIDEO_URL))
