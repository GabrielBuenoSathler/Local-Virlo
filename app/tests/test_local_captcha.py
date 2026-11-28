"""Known image geometry checks for the optional local CAPTCHA solver."""

import unittest

import cv2
import numpy as np

from local_virlo.local_captcha import puzzle_position, rotation_angle


def png(image):
    return cv2.imencode(".png", image)[1].tobytes()


class ImageTests(unittest.TestCase):
    def test_puzzle_finds_known_crop_with_transparent_padding(self):
        rng = np.random.default_rng(42)
        background = rng.integers(0, 256, (100, 300, 3), dtype=np.uint8)
        piece = np.zeros((50, 50, 4), dtype=np.uint8)
        piece[5:45, 5:45, :3] = background[30:70, 130:170]
        piece[5:45, 5:45, 3] = 255
        self.assertEqual(puzzle_position(png(background), png(piece)), (125, 300))

    def test_rotation_finds_known_angle(self):
        rng = np.random.default_rng(2)
        image = cv2.GaussianBlur(rng.integers(0, 256, (300, 300, 3), dtype=np.uint8), (21, 21), 0)
        center = image[60:240, 60:240]
        rotated = cv2.warpAffine(center, cv2.getRotationMatrix2D((89.5, 89.5), 60, 1), (180, 180))
        self.assertAlmostEqual(rotation_angle(png(image), png(rotated), 0.6), 60, delta=2)

    def test_invalid_or_empty_pieces_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "decode"):
            puzzle_position(b"not an image", b"not an image")
        background = np.zeros((100, 300, 3), np.uint8)
        with self.assertRaisesRegex(ValueError, "empty"):
            puzzle_position(png(background), png(np.zeros((50, 50, 4), np.uint8)))


if __name__ == "__main__":
    unittest.main()
