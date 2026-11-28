# TikTok feed and niche search

## Project layout

| Path | Contents |
| --- | --- |
| `local_virlo/` | CLI, TikTok collector, and video models |
| `local_virlo/api/` | FastAPI application, configuration, schemas, and services |
| `local_virlo/api/routes/` | HTTP endpoints |
| `scripts/` | Standalone downloader script |
| `tests/` | Offline tests |
| `.env.example` | Template for local configuration |

Use `python -m local_virlo` for the CLI and `local_virlo.api.application:app`
for the ASGI entry point. The root modules `main.py`, `api_main.py`, and
`models.py` also support existing commands and imports.

## HTTP API (FastAPI)

Install the dependencies and start the development server:

```bash
poetry install
poetry run playwright install chromium
poetry run uvicorn local_virlo.api.application:app --reload
```

The interactive documentation is available at `http://127.0.0.1:8000/docs`.
The main endpoints are:

```text
GET /health
GET /api/v1/videos/trending?count=30&timeout=120
GET /api/v1/videos/search?query=pecuária&count=30&timeout=120
```

API settings can be changed with `API_DEFAULT_TIMEOUT`,
`API_MAX_VIDEO_COUNT`, and `API_LOCAL_CAPTCHA`. Browser and TikTok session
settings are shared with the CLI described below.

## CLI

Run with Python 3.13 (the version used for local validation):

```bash
poetry install
poetry run playwright install chromium
```

If `.env` does not exist, copy `.env.example` to `.env`. Optionally set `ms_token`
to the value of the `msToken` cookie from your browser on tiktok.com. Existing
environment variables take precedence. Never commit `.env`.

```bash
poetry run python -m local_virlo --count 1
poetry run python -m local_virlo
```

The default is 30 distinct videos from TikTok's For You feed. Each video is
printed as one normalized JSON line using `VideoStats` from `local_virlo/models.py`:

```json
{"play_count": 150000, "like_count": 12000, "comment_count": 350, "share_count": 800, "favorite_count": 1500, "video_url": "https://www.tiktok.com/@example/video/7412345678901234567", "published_at": "2024-09-08T12:00:00Z"}
```

Both the CLI and API include `published_at`, the video's publication date and
time in ISO 8601 (UTC). The value is `null` if TikTok does not provide a valid
publication timestamp.

The browser opens the public feed and reads its actual
recommendation responses while advancing through videos. This avoids the empty
responses produced by the previous TikTokApi-generated recommendation requests.
Explore, search, and unrelated API responses are excluded in feed mode.

To collect videos about a niche, use a keyword or hashtag:

```bash
poetry run python -m local_virlo --search "pecuária de precisão" --count 30 --headed --timeout 300
poetry run python -m local_virlo --search "#agro" --count 10 > agro.jsonl
```

Search mode opens the Videos search page and scrolls to load more results.
Only search responses for that keyword are collected; feed recommendations are
excluded. The output remains one normalized stats object per line, including its
TikTok video link, with duplicate
video IDs removed before output. Search relevance comes from TikTok, not a local hashtag filter
or a ranking of fastest-growing videos. Search may require login or verification;
use `--headed` to complete those prompts. If TikTok reports no more results before
the requested count, the program exits with an error and keeps the partial output.

The `VideoStats` model normalizes the engagement counters when consuming these
objects from Python:

```python
from local_virlo.models import VideoStats

stats = VideoStats.from_video(video)
print(stats.play_count, stats.like_count)
print(stats.to_dict())
```

It maps TikTok's `playCount`, `diggCount`, `commentCount`, `shareCount`, and
`collectCount` fields to typed snake_case attributes. Missing counters default to
zero, and both numeric values and numeric strings (as returned by `statsV2`) are
accepted.

To validate a direct TikTok video link from a collected result:

```python
from local_virlo.video_links import validate_video_url

result = validate_video_url("https://www.tiktok.com/@fbfragrances/video/7672310064866250004")
```

The function returns `True` when the TikTok page confirms the video, `False`
for an invalid direct link or a confirmed missing video, and `None` when the
check is inconclusive. It accepts direct video URLs from `tiktok.com` and
`www.tiktok.com`, with optional tracking parameters.

Without a token, TikTok creates an anonymous browser session. Tokens may expire.
The program skips optional login prompts using the page's own Skip control.
If TikTok requires login or verification, use `--headed` to inspect the page.

If pagination asks for your birthday or login, run:

```bash
poetry run python -m local_virlo --headed --timeout 300
```

Complete the prompt yourself in the browser. A visible run saves cookies and
local storage to `.tiktok-session.json` with owner-only permissions. Later runs
load that session automatically; its cookies take precedence over `ms_token`.
This file can contain login credentials;
it is ignored by Git. Delete it to start a fresh session. The collector never
fills in personal details on your behalf.
Interrupted runs (`Ctrl+C`) leave the existing session file unchanged.

The overall timeout is 120 seconds; change it with `--timeout 240`, for example.
A failed request or timeout produces a nonzero exit code. A timeout can leave
partial JSON output; check the exit code before treating a batch as complete.

Use `--headed` on a desktop to see the browser. Set `TIKTOK_BROWSER` to
`chromium`, `firefox`, or `webkit`; install the corresponding Playwright browser
before selecting it.

The program requires browser process permissions, DNS, and HTTPS access to
TikTok. A sandbox that denies these capabilities cannot run the collector.
It uses [Playwright](https://playwright.dev/python/). The default mode requires
no third-party API service or API key.

## Local CAPTCHA solver

Install the optional OpenCV dependencies, then enable the local solver:

```bash
poetry install --with local
poetry run python -m local_virlo --local-captcha --search "#agro" --count 10 --timeout 180
```

All image analysis runs on this computer. Images come from the TikTok challenge;
they are not sent to a solver service. No API key or credits are needed.
`--local-captcha` takes precedence over `SADCAPTCHA_API_KEY` and disables that
integration for the run. Internet access to TikTok is still required.

The local solver implements puzzle matching with Sobel edges and circular image
alignment for rotation challenges, then moves the real browser slider and waits
for the dialog to disappear. It attempts at most three submissions per detected
challenge. Unsupported challenge types and rejected answers stop the run with
an error; success is not guaranteed. Mandatory account login remains separate
from CAPTCHA solving. A saved authenticated session can be reused.

Run its image geometry tests after installing the local dependencies:

```bash
poetry run python -m unittest -v tests.test_collector tests.test_local_captcha
```

For automatic CAPTCHA solving, the optional
[tiktok-captcha-solver](https://github.com/gbiz123/tiktok-captcha-solver) integration
loads the SadCaptcha extension into Chromium:

```bash
poetry install --with captcha
poetry run playwright install chromium
```

Set `SADCAPTCHA_API_KEY` to your SadCaptcha API key in `.env` and keep
`TIKTOK_BROWSER=chromium`. Then run the same collector command:

```bash
poetry run python -m local_virlo --search "#agro" --count 10 --timeout 300
```

The extension downloads from GitHub at startup and sends CAPTCHA images to
SadCaptcha for solving; a valid key and service credits are required. Both
headed and headless runs use the extension. Firefox and WebKit are rejected
when a key is configured. Clear the key to return to the default mode.
Cookies and local storage from `.tiktok-session.json` are restored in the
temporary Chromium profile, which is removed when the browser closes.
Visible runs continue to save the session as before. CAPTCHA solving does not
complete birthday or login prompts; those still require `--headed` and your input.

Run the offline response filtering, pagination, and cancellation tests with:

```bash
poetry run python -m unittest -v tests.test_models tests.test_collector tests.test_api
```
