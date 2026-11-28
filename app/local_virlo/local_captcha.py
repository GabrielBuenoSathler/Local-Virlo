"""Local OpenCV matching and browser interaction for TikTok slider puzzles.

Uses the Sobel/template-matching approach explored by:
https://github.com/Gisnsl/tiktok-captcha-solver
No Android identity generation, signature service, or solver API is used.
"""

import asyncio
import base64

import cv2
import numpy as np
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

WRAPPER = ".captcha-verify-container, .captcha-disable-scroll"
BACKGROUND = "#captcha-verify-image"
PIECE = "img.captcha_verify_img_slide, .captcha-verify-container .cap-absolute img"
HANDLE = ".secsdk-captcha-drag-icon"
INNER = "[data-testid=whirl-inner-img], .captcha-verify-container img.cap-absolute"
OUTER = "[data-testid=whirl-outer-img], .captcha-verify-container img:not(.cap-absolute)"


def puzzle_position(background, piece, *, piece_width=None):
    """Return the full piece image's target x and background's native width."""
    background = cv2.imdecode(np.frombuffer(background, np.uint8), cv2.IMREAD_COLOR)
    piece = cv2.imdecode(np.frombuffer(piece, np.uint8), cv2.IMREAD_UNCHANGED)
    if background is None or piece is None:
        raise ValueError("Could not decode CAPTCHA images.")
    if piece_width is not None:
        ratio = piece_width / piece.shape[1]
        piece = cv2.resize(piece, (round(piece_width), max(1, round(piece.shape[0] * ratio))))
    if piece.shape[0] > background.shape[0] or piece.shape[1] >= background.shape[1]:
        raise ValueError("Unexpected CAPTCHA image dimensions.")

    def edges(image):
        if image.ndim == 3:
            image = cv2.cvtColor(image[:, :, :3], cv2.COLOR_BGR2GRAY)
        dx = cv2.convertScaleAbs(cv2.Sobel(image, cv2.CV_16S, 1, 0))
        dy = cv2.convertScaleAbs(cv2.Sobel(image, cv2.CV_16S, 0, 1))
        return cv2.addWeighted(dx, 0.5, dy, 0.5, 0)

    mask = None
    if piece.ndim == 3 and piece.shape[2] == 4:
        mask = cv2.erode((piece[:, :, 3] > 200).astype(np.uint8), np.ones((3, 3), np.uint8))
        if np.count_nonzero(mask) < 16:
            raise ValueError("CAPTCHA piece is empty.")
    template = edges(piece)
    if np.count_nonzero(template if mask is None else template * mask) < 8:
        raise ValueError("CAPTCHA piece has insufficient image detail.")
    scores = cv2.matchTemplate(edges(background), template, cv2.TM_CCORR_NORMED, mask=mask)
    scores[~np.isfinite(scores)] = -1
    _, confidence, _, position = cv2.minMaxLoc(scores)
    if confidence < 0.3:
        raise ValueError("Could not locate the CAPTCHA piece confidently.")
    return position[0], background.shape[1]


async def _image_bytes(context, locator):
    source = await locator.get_attribute("src")
    if not source:
        raise RuntimeError("CAPTCHA image has no source.")
    if source.startswith("data:image/") and ";base64," in source:
        return base64.b64decode(source.split(",", 1)[1], validate=True)
    response = await context.request.get(source, timeout=10000)
    if not response.ok:
        raise RuntimeError(f"CAPTCHA image returned HTTP {response.status}.")
    return await response.body()


def rotation_angle(outer_bytes, inner_bytes, radius_ratio):
    """Find clockwise inner rotation by matching colors across the circular seam."""
    outer = cv2.imdecode(np.frombuffer(outer_bytes, np.uint8), cv2.IMREAD_COLOR)
    inner = cv2.imdecode(np.frombuffer(inner_bytes, np.uint8), cv2.IMREAD_COLOR)
    if outer is None or inner is None or not 0 < radius_ratio < 1:
        raise ValueError("Invalid rotation CAPTCHA images.")
    angles = np.arange(720) * (2 * np.pi / 720)

    def ring(image, radius):
        cx, cy = (image.shape[1] - 1) / 2, (image.shape[0] - 1) / 2
        x = (cx + radius * np.cos(angles)).astype(np.float32).reshape(1, -1)
        y = (cy + radius * np.sin(angles)).astype(np.float32).reshape(1, -1)
        return cv2.remap(image, x, y, cv2.INTER_LINEAR).astype(np.float32)[0]

    inside = ring(inner, (inner.shape[1] - 1) / 2 - 2)
    outside = ring(outer, outer.shape[1] * radius_ratio / 2 + 2)
    scores = [np.mean((np.roll(inside, shift, axis=0) - outside) ** 2) for shift in range(720)]
    return float(np.argmin(scores)) / 2


async def _rotation(page, frame):
    inner, outer = frame.locator(INNER).first, frame.locator(OUTER).first
    inner_bytes, outer_bytes = await asyncio.gather(
        _image_bytes(page.context, inner), _image_bytes(page.context, outer),
    )
    # offsetWidth is unaffected by CSS rotation (bounding boxes are not).
    inner_width = await inner.evaluate("el => el.offsetWidth")
    outer_width = await outer.evaluate("el => el.offsetWidth")
    angle = await asyncio.to_thread(rotation_angle, outer_bytes, inner_bytes, inner_width / outer_width)
    handle = frame.locator(HANDLE).first
    box = await handle.bounding_box()
    if box is None:
        raise RuntimeError("Rotation slider is not visible.")
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    async def relative_angle():
        script = "el => {const m = new DOMMatrix(getComputedStyle(el).transform); return Math.atan2(m.b,m.a)*180/Math.PI;}"
        return await inner.evaluate(script) - await outer.evaluate(script)

    await page.mouse.move(x, y)
    await page.mouse.down()
    try:
        initial = await relative_angle()
        await page.mouse.move(x + 8, y, steps=8)
        await page.wait_for_timeout(100)
        rate = ((await relative_angle() - initial + 180) % 360 - 180) / 8
        if abs(rate) < 0.01:
            raise RuntimeError("Rotation slider did not move the images.")
        distance = (angle if rate > 0 else (-angle) % 360) / abs(rate)
        track = await handle.locator("..").locator("..").bounding_box()
        if track is None or distance > track["width"] - box["width"] + 5:
            raise RuntimeError("Rotation solution exceeds slider travel.")
        await page.mouse.move(x + distance, y, steps=max(30, round(distance)))
        await page.wait_for_timeout(250)
    finally:
        await page.mouse.up()


async def solve_if_present(page, *, retries=3):
    """Try visible slider challenges; only report success after dismissal."""
    frame = None
    for candidate in page.frames:
        if await candidate.locator(WRAPPER).first.is_visible():
            frame = candidate
            break
    if frame is None:
        return False
    # The dialog appears before its images and drag controls finish loading.
    try:
        await frame.locator(HANDLE).first.wait_for(state="visible", timeout=10000)
        await frame.wait_for_function(
            "selector => Array.from(document.querySelectorAll(selector)).some(el => el.complete && el.naturalWidth > 0)",
            arg=f"{PIECE}, {INNER}", timeout=10000,
        )
    except PlaywrightTimeoutError as exc:
        raise RuntimeError("CAPTCHA did not load a supported puzzle or rotation control.") from exc
    for _ in range(retries):
        if await frame.locator(INNER).first.is_visible():
            await _rotation(page, frame)
            try:
                await frame.locator(WRAPPER).first.wait_for(state="hidden", timeout=5000)
                return True
            except PlaywrightTimeoutError:
                continue
        background = frame.locator(BACKGROUND).first
        piece = frame.locator(PIECE).first
        handle = frame.locator(HANDLE).first
        if not await piece.is_visible() or not await handle.is_visible():
            raise RuntimeError("Local CAPTCHA solver supports puzzle and rotation challenges; this challenge is unsupported.")
        await background.wait_for(state="visible", timeout=5000)
        background_bytes, piece_bytes = await asyncio.gather(
            _image_bytes(page.context, background), _image_bytes(page.context, piece),
        )
        bg_box, piece_box, handle_box = await asyncio.gather(
            background.bounding_box(), piece.bounding_box(), handle.bounding_box(),
        )
        if not all((bg_box, piece_box, handle_box)):
            raise RuntimeError("CAPTCHA controls disappeared before solving.")
        raw_background = cv2.imdecode(np.frombuffer(background_bytes, np.uint8), cv2.IMREAD_COLOR)
        if raw_background is None:
            raise RuntimeError("Could not decode CAPTCHA background.")
        scale = bg_box["width"] / raw_background.shape[1]
        x, _ = await asyncio.to_thread(
            puzzle_position, background_bytes, piece_bytes,
            piece_width=piece_box["width"] / scale,
        )
        target_x = bg_box["x"] + x * scale
        start_x = handle_box["x"] + handle_box["width"] / 2
        start_y = handle_box["y"] + handle_box["height"] / 2
        await page.mouse.move(start_x, start_y)
        await page.mouse.down()
        try:
            # Observe the moving piece: slider travel and piece travel can differ.
            mouse_x = start_x
            for _ in range(400):
                current = await piece.bounding_box()
                if current is None:
                    break
                remaining = target_x - current["x"]
                if abs(remaining) <= 1:
                    break
                mouse_x += max(-3, min(3, remaining))
                if abs(mouse_x - start_x) > bg_box["width"] * 2:
                    break
                await page.mouse.move(mouse_x, start_y)
                await asyncio.sleep(0.01)
        finally:
            await page.mouse.up()
        try:
            await frame.locator(WRAPPER).first.wait_for(state="hidden", timeout=5000)
            return True
        except PlaywrightTimeoutError:
            pass
    raise RuntimeError(f"Local CAPTCHA verification failed after {retries} attempts.")
