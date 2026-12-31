from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from lms_shared.errors import AppError

from lms_plugin_runner import api


def create_app() -> FastAPI:
    application = FastAPI(title="lms-plugin-runner")
    application.include_router(api.router)

    @application.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    return application


app = create_app()
