"""FastAPI application factory."""

import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from local_virlo.api.config import Settings
from local_virlo.api.routes.health import router as health_router
from local_virlo.api.routes.videos import router as videos_router
from local_virlo.api.services import VideoCollector


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="API para coleta de métricas e vídeos públicos do TikTok.",
    )
    app.state.settings = settings
    app.state.video_collector = VideoCollector(settings)

    app.include_router(health_router)
    app.include_router(videos_router, prefix=settings.api_prefix)

    @app.exception_handler(RuntimeError)
    async def collector_error(_request: Request, exc: RuntimeError) -> JSONResponse:
        message = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        for key in ("ms_token", "MS_TOKEN", "SADCAPTCHA_API_KEY"):
            secret = os.getenv(key)
            if secret:
                message = message.replace(secret, "[REDACTED]")
        return JSONResponse(status_code=502, content={"detail": message})

    return app


app = create_app()
