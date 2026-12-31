from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from uuid import UUID

_request_context: ContextVar[RequestContext | None] = ContextVar(
    "request_context", default=None
)


@dataclass(frozen=True)
class RequestContext:
    request_id: str
    trace_id: str
    tenant_id: UUID | None = None
    user_id: UUID | None = None


def set_context(ctx: RequestContext) -> Token[RequestContext | None]:
    return _request_context.set(ctx)


def get_context() -> RequestContext | None:
    return _request_context.get()


def reset_context(token: Token[RequestContext | None]) -> None:
    _request_context.reset(token)
