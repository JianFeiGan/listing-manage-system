from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from lms_shared.errors import AppError
from lms_shared.logging import configure_logging
from lms_shared.observability import setup_observability

from lms_product.api import (
    categories,
    development,
    development_tasks,
    internal,
    products,
    samples,
)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """启动时配置日志，关闭时释放数据库引擎。"""
    configure_logging("product")
    try:
        yield
    finally:
        engine = getattr(application.state, "engine", None)
        if engine is not None:
            await engine.dispose()
            application.state.engine = None
            application.state.session_factory = None


def create_app() -> FastAPI:
    application = FastAPI(title="lms-product", lifespan=lifespan)
    setup_observability(application, "product")
    application.include_router(categories.router)
    application.include_router(development.router)
    application.include_router(development_tasks.router)
    application.include_router(samples.router)
    application.include_router(products.router)
    # 内部接口不带 /api/v1 前缀，由内部令牌 + X-Tenant-Id 认证
    application.include_router(internal.router)

    @application.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    return application


app = create_app()
