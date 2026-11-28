"""Tests for normalized TikTok response models."""

import unittest

from local_virlo.models import VideoStats


class VideoStatsTests(unittest.TestCase):
    def test_converts_tiktok_stats_to_typed_model(self):
        stats = VideoStats.from_dict({
            "playCount": 150000,
            "diggCount": 12000,
            "commentCount": 350,
            "shareCount": 800,
            "collectCount": 1500,
        })

        self.assertEqual(stats.play_count, 150000)
        self.assertEqual(stats.like_count, 12000)
        self.assertEqual(stats.comment_count, 350)
        self.assertEqual(stats.share_count, 800)
        self.assertEqual(stats.favorite_count, 1500)

    def test_accepts_string_counts_from_stats_v2(self):
        stats = VideoStats.from_video({
            "statsV2": {"playCount": "42", "diggCount": "7"},
        })

        self.assertEqual(stats.play_count, 42)
        self.assertEqual(stats.like_count, 7)
        self.assertEqual(stats.comment_count, 0)

    def test_serializes_with_normalized_names(self):
        self.assertEqual(VideoStats(play_count=10, like_count=2).to_dict(), {
            "play_count": 10,
            "like_count": 2,
            "comment_count": 0,
            "share_count": 0,
            "favorite_count": 0,
        })

    def test_rejects_invalid_or_negative_counts(self):
        for value in (True, "invalid", -1):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "playCount"):
                    VideoStats.from_dict({"playCount": value})


if __name__ == "__main__":
    unittest.main()
