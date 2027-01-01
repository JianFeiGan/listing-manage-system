from __future__ import annotations

from lms_shared.errors import AppError


class SupplyUpstreamError(AppError):
    """调用上游服务（如 product 内部接口）失败。"""

    code = "UPSTREAM_ERROR"
    status_code = 502


class UnprocessableEntityError(AppError):
    """业务参数校验失败（422）。"""

    code = "VALIDATION_ERROR"
    status_code = 422
