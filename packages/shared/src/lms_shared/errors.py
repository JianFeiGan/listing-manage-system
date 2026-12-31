from typing import ClassVar


class AppError(Exception):
    code: ClassVar[str] = "INTERNAL_ERROR"
    status_code: ClassVar[int] = 500

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(AppError):
    code = "NOT_FOUND"
    status_code = 404


class UnauthenticatedError(AppError):
    code = "UNAUTHENTICATED"
    status_code = 401


class PermissionDeniedError(AppError):
    code = "PERMISSION_DENIED"
    status_code = 403


class ConflictError(AppError):
    code = "CONFLICT"
    status_code = 409
