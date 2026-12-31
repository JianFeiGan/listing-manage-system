from __future__ import annotations

import time

from redis.asyncio import Redis

WINDOW_SECONDS = 60


async def check_rate_limit(redis: Redis, *, subject: str, limit: int) -> tuple[bool, int]:
    """Redis 固定窗口限流：返回 (是否放行, 建议重试秒数)。"""
    window = int(time.time()) // WINDOW_SECONDS
    key = f"rate:{subject}:{window}"
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, WINDOW_SECONDS, nx=True)
        pipe.ttl(key)
        results = await pipe.execute()

    count = int(results[0])
    ttl = int(results[2])
    retry_after = max(1, ttl) if ttl > 0 else WINDOW_SECONDS
    return count <= limit, retry_after
