from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from lms_shared.errors import AppError
from lms_shared.logging import configure_logging
from lms_shared.observability import setup_observability

from lms_platform.api import accounts, oauth


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """启动时配置日志，关闭时释放数据库引擎。"""
    configure_logging("platform")
    try:
        yield
    finally:
        engine = getattr(application.state, "engine", None)
        if engine is not None:
            await engine.dispose()
            application.state.engine = None
            application.state.session_factory = None


def create_app() -> FastAPI:
    application = FastAPI(title="lms-platform", lifespan=lifespan)
    setup_observability(application, "platform")
    application.include_router(accounts.router)
    application.include_router(oauth.router)

    @application.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    return application


app = create_app()
