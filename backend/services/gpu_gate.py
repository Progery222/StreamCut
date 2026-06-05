"""Cross-process GPU gate.

Celery runs prefork (`--concurrency=N`), so there are N independent OS processes.
An in-process ``asyncio.Semaphore`` only coordinates coroutines inside ONE event loop,
so it cannot bound total GPU usage across those processes. This module gates ALL GPU
consumers (faster-whisper inference, YOLO reframer, NVENC encode) through a single Redis
counting-semaphore of ``settings.gpu_concurrency`` slots, shared by every worker process.

The pattern mirrors the local-batch slot semaphore already used in ``worker.py``
(``_release_batch_slot`` + the ``_redis.set(nx=True, ex=...)`` loop).
"""

import asyncio
import contextlib
import logging

import redis as redis_lib
from config import settings

logger = logging.getLogger(__name__)

_redis = redis_lib.from_url(settings.redis_url)

_SLOT_PREFIX = "gpu:slot:"
_ACQUIRE_POLL_SECONDS = 0.5


def _slot_keys() -> list[str]:
    n = max(1, settings.gpu_concurrency)
    return [f"{_SLOT_PREFIX}{i}" for i in range(n)]


def _holds(key: str, holder: str) -> bool:
    val = _redis.get(key)
    if not val:
        return False
    return (val.decode() if isinstance(val, bytes) else val) == holder


def release_gpu_slots(holder: str) -> None:
    """Release every GPU slot held by ``holder``. Idempotent; safe to call more than once.

    Called from the ``task_revoked`` handler so a revoked task frees its slot immediately
    instead of waiting for the TTL backstop.
    """
    for key in _slot_keys():
        if _holds(key, holder):
            _redis.delete(key)


async def _acquire(holder: str) -> str:
    ttl = settings.gpu_slot_ttl_seconds
    while True:
        for key in _slot_keys():
            if _redis.set(key, holder, nx=True, ex=ttl):
                return key
        await asyncio.sleep(_ACQUIRE_POLL_SECONDS)


def encode_gate(holder: str):
    """GPU gate for NVENC encode subprocesses; a no-op async context when GPU encoding is off.

    Encodes only contend for the GPU when ``use_gpu_encoder`` is on (otherwise libx264/CPU),
    so gating them only then keeps the libx264 path lock-free.
    """
    if settings.use_gpu_encoder and holder:
        return gpu_slot(holder)
    return contextlib.nullcontext()


@contextlib.asynccontextmanager
async def gpu_slot(holder: str):
    """Acquire one GPU slot, blocking cooperatively until one frees, and release on exit.

    ``holder`` identifies the owning job (use job_id) so ``release_gpu_slots`` and the
    ``task_revoked`` handler can free a leaked slot. ``gpu_slot_ttl_seconds`` is the
    crash backstop if a holder is SIGKILLed before ``finally`` runs.

    Acquisitions must NOT be nested for the same job when ``gpu_concurrency`` could be
    exhausted by that job's own holds — gate individual leaf GPU operations, not chains.
    """
    key = await _acquire(holder)
    try:
        yield
    finally:
        if _holds(key, holder):
            _redis.delete(key)
