import asyncio
import hashlib
import logging
import re
import subprocess
import time
from pathlib import Path

from config import settings

logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}


async def communicate_with_timeout(proc, name: str = "subprocess", timeout: int | None = None):
    """Await ``proc.communicate()`` bounded by a timeout; kill the process if it overruns.

    A hung ffmpeg/ffprobe/yt-dlp must not wedge a Celery worker slot forever (only ~2 exist).
    """
    if timeout is None:
        timeout = settings.ffmpeg_subprocess_timeout_seconds
    try:
        return await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"{name} timed out after {timeout}s") from None


# Runtime NVENC availability, re-probed periodically. GPU access on shared hosts can vanish
# mid-run (e.g. a host `systemctl daemon-reload` strips the NVIDIA device cgroup from running
# containers), so a one-time startup check is not enough.
_NVENC_PROBE_TTL_SEC = 60.0
_nvenc_state: dict[str, float | bool | None] = {"ok": None, "ts": 0.0}


def _nvenc_usable() -> bool:
    """True if h264_nvenc can actually encode right now. Result cached for _NVENC_PROBE_TTL_SEC."""
    now = time.monotonic()
    cached = _nvenc_state["ok"]
    if cached is not None and now - _nvenc_state["ts"] < _NVENC_PROBE_TTL_SEC:
        return cached
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=256x256:d=0.1",
                "-c:v",
                "h264_nvenc",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            timeout=15,
        )
        ok = proc.returncode == 0
    except Exception:
        ok = False
    if ok != cached:
        if ok:
            logger.info("NVENC available — rendering on GPU (h264_nvenc)")
        else:
            logger.warning("NVENC unavailable — rendering falls back to CPU (libx264)")
    _nvenc_state["ok"] = ok
    _nvenc_state["ts"] = now
    return ok


def ffmpeg_video_codec_args(crf: int = 23, preset: str = "fast") -> list[str]:
    """Return ffmpeg video codec args: libx264 by default, h264_nvenc when USE_GPU_ENCODER=true.

    `crf`/`preset` apply to libx264 path; NVENC uses `gpu_encoder_preset`/`gpu_encoder_cq` from settings.
    Inserts `-pix_fmt yuv420p` on the NVENC path for broad player compatibility.

    Even with USE_GPU_ENCODER=true, falls back to libx264 when NVENC is not currently usable, so a
    lost GPU degrades renders to CPU instead of hard-failing the whole job.
    """
    if settings.use_gpu_encoder and _nvenc_usable():
        return [
            "-c:v",
            "h264_nvenc",
            "-preset",
            settings.gpu_encoder_preset,
            "-cq",
            str(settings.gpu_encoder_cq),
            "-pix_fmt",
            "yuv420p",
        ]
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]


def resolve_under_root(root: Path, subpath: str | None) -> Path:
    """Resolve `subpath` (forward-slash relative path) under `root`. Returns resolved Path.

    Raises ValueError if the resolved path escapes the root (path traversal).
    """
    root_abs = root.resolve()
    if not subpath:
        return root_abs
    sub = subpath.replace("\\", "/").strip("/")
    if not sub:
        return root_abs
    candidate = (root_abs / sub).resolve()
    if not candidate.is_relative_to(root_abs):
        raise ValueError(f"Путь выходит за пределы корня: {subpath!r}")
    return candidate


def safe_filename(text: str, max_length: int = 50) -> str:
    safe = re.sub(r"[^\w\s\-]", "", text, flags=re.UNICODE)
    safe = re.sub(r"[-\s]+", "-", safe).strip("-")
    return safe[:max_length] or "video"


def url_to_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:12]


def cleanup_old_files(directory: Path, max_age_hours: int = 24):
    import shutil
    import time

    cutoff = time.time() - (max_age_hours * 3600)
    for item in directory.iterdir():
        # TOCTOU-safe: a concurrent job may delete a file between iterdir() and stat()/unlink().
        # Skip such items instead of letting one FileNotFoundError abort the whole cleanup pass
        # (which would let the disk slowly fill on the shared host).
        try:
            if item.stat().st_mtime >= cutoff:
                continue
            if item.is_file():
                item.unlink(missing_ok=True)
            elif item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
        except FileNotFoundError:
            continue
        except OSError as e:
            logger.warning(f"cleanup_old_files: пропуск {item}: {e}")


def cleanup_directory(directory: Path):
    """Remove all files and subdirectories in a directory."""
    import shutil

    if not directory.exists():
        return
    for item in directory.iterdir():
        if item.is_file():
            item.unlink(missing_ok=True)
        elif item.is_dir():
            shutil.rmtree(item)
