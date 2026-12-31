from __future__ import annotations

MAX_ATTEMPTS = 5
_MAX_DELAY_SECONDS = 60


def next_delay(attempt: int) -> float:
    """第 attempt 次失败后的重试延迟（秒）：指数退避且封顶 60 秒。"""
    return float(min(2**attempt, _MAX_DELAY_SECONDS))
