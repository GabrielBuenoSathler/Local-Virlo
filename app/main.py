"""Entry point for the video collector CLI."""

from local_virlo.cli import main
from local_virlo.collector import trending_videos

__all__ = ["main", "trending_videos"]

if __name__ == "__main__":
    raise SystemExit(main())
