"""Dependency-free per-IP rate limiting (fixed window) backed by Redis.

Protects expensive unauthenticated endpoints — bcrypt on /auth/* and yt-dlp on
/video-info / /download-video — from being hammered into starving the pipeline's CPU.
FastAPI runs these sync dependencies in its threadpool, so the blocking Redis call
does not touch the event loop.
"""

import redis as redis_lib
from config import settings
from fastapi import HTTPException, Request

_redis = redis_lib.from_url(settings.redis_url)


def rate_limit(max_per_minute: int, bucket: str):
    """Return a FastAPI dependency that allows `max_per_minute` requests per client IP per 60s."""

    def _dep(request: Request) -> None:
        ip = request.client.host if request.client else "unknown"
        key = f"ratelimit:{bucket}:{ip}"
        count = _redis.incr(key)
        if count == 1:
            _redis.expire(key, 60)
        if count > max_per_minute:
            raise HTTPException(status_code=429, detail="Слишком много запросов, попробуйте через минуту")

    return _dep
