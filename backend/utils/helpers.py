import hashlib
import re
from pathlib import Path

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}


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
