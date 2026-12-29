"""Limits how often something may happen in one minute. Counted in Valkey."""

import logging
import time

import redis

import queue_client
from errors import AppError

logger = logging.getLogger("bas")
WINDOW = 60
_off_until = 0.0


def _count(key: str) -> tuple[int, int]:
    """Adds one. Returns the count in this window and the seconds left in it."""
    with queue_client.client.pipeline() as p:
        p.set(key, 0, ex=WINDOW, nx=True)
        p.incr(key)
        p.ttl(key)
        _, count, seconds_left = p.execute()
    return count, max(1, seconds_left)


def check(name: str, limit: int) -> None:
    global _off_until
    if time.monotonic() < _off_until:
        return
    try:
        count, seconds_left = _count(f"ratelimit:{name}")
    except redis.RedisError:
        # Better no limit for a while than nobody can log in. Waiting before the
        # next try keeps the API fast.
        logger.error("Valkey is not reachable. Rate limits are off for 30 seconds")
        _off_until = time.monotonic() + 30
        return
    if count > limit:
        raise AppError(
            429,
            "rate_limited",
            f"Too many requests. Try again in {seconds_left} seconds",
            headers={"Retry-After": str(seconds_left)},
        )
