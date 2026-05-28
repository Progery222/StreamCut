import hashlib
import re
from pathlib import Path

from config import settings

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}


def ffmpeg_video_codec_args(crf: int = 23, preset: str = "fast") -> list[str]:
    """Return ffmpeg video codec args: libx264 by default, h264_nvenc when USE_GPU_ENCODER=true.

    `crf`/`preset` apply to libx264 path; NVENC uses `gpu_encoder_preset`/`gpu_encoder_cq` from settings.
    Inserts `-pix_fmt yuv420p` on the NVENC path for broad player compatibility.
    """
    if settings.use_gpu_encoder:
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
    import time

    cutoff = time.time() - (max_age_hours * 3600)
    for item in directory.iterdir():
        if item.stat().st_mtime < cutoff:
            if item.is_file():
                item.unlink()
            elif item.is_dir():
                import shutil

                shutil.rmtree(item)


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
