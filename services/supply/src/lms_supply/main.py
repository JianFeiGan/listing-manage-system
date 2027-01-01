from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from lms_shared.errors import AppError
from lms_shared.logging import configure_logging
from lms_shared.observability import setup_observability
from lms_shared.relay import run_relay_forever

from lms_supply.api import (
    inventory,
    inventory_tools,
    logistics,
    purchase,
    suppliers,
    transfers_counts,
    warehouses,
)
from lms_supply.service import _session_factory_for
from lms_supply.settings import SupplySettings


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """启动时开启 outbox relay 后台任务（broker 不可达不阻塞启动），关闭时停止并释放引擎。"""
    configure_logging("supply")
    settings = SupplySettings()  # type: ignore[call-arg]
    stop = asyncio.Event()
    task = asyncio.create_task(
        run_relay_forever(
            _session_factory_for(application.state),
            settings.rabbitmq_url,
            stop=stop,
        )
    )
    try:
        yield
    finally:
        stop.set()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        engine = getattr(application.state, "engine", None)
        if engine is not None:
            await engine.dispose()
            application.state.engine = None
            application.state.session_factory = None


def create_app() -> FastAPI:
    application = FastAPI(title="lms-supply", lifespan=lifespan)
    setup_observability(application, "supply")
    application.include_router(warehouses.router)
    application.include_router(inventory.router)
    application.include_router(suppliers.router)
    application.include_router(purchase.router)
    application.include_router(transfers_counts.router)
    application.include_router(inventory_tools.router)
    application.include_router(logistics.router)

    @application.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    return application


app = create_app()
