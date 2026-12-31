from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from lms_shared.errors import AppError
from lms_shared.observability import setup_observability

from lms_identity.api import audit, auth, rbac
from lms_identity.api import platform as platform_api


def create_app() -> FastAPI:
    application = FastAPI(title="lms-identity")
    setup_observability(application, "identity")
    application.include_router(auth.router)
    application.include_router(platform_api.router)
    application.include_router(rbac.router)
    application.include_router(audit.router)

    @application.exception_handler(AppError)
    async def _handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    return application


app = create_app()
