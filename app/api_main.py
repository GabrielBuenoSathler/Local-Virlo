"""ASGI entry point. Run with: uvicorn api_main:app --reload"""

from local_virlo.api.application import app

__all__ = ["app"]
