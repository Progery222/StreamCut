import asyncio
import hashlib
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path

import yt_dlp
from config import settings
from yt_dlp.networking.impersonate import ImpersonateTarget

logger = logging.getLogger(__name__)

# Impersonation targets tried, in order, after a Rumble Cloudflare 403 with the default (chrome).
RUMBLE_IMPERSONATE_FALLBACKS = ("safari", "firefox")

# Parallel fragment downloads for HLS/DASH sources. Rumble serves 1080p as HLS (10 s ~6 MB
# fragments); one-at-a-time fetching capped at ~1.4 MiB/s, 4 in parallel measured 5.4-8.5 MiB/s
# from by01 (2026-09-30; percent is clamped because parallel fragments overshoot the
# size estimate). Progressive single-file formats (most YouTube) are unaffected.
HLS_CONCURRENT_FRAGMENTS = 4


class RumbleBlockedError(Exception):
    """Rumble blocked the request with a Cloudflare HTTP 403 challenge.

    Distinct from a generic yt-dlp DownloadError so the API/pipeline can surface a clean
    user-facing message instead of a raw extractor traceback.
    """


def _link_or_copy(src: Path, dst: Path) -> None:
    """Make ``dst`` a hard link to ``src``; copy only when linking is impossible.

    The job file and its URL cache entry live in the same downloads dir, so a hard link keeps
    one set of blocks on disk instead of two full copies of every source video (2026-11-23 the
    copies filled by01's root disk). Nothing writes into these files after download — ffmpeg,
    cv2 and the uploaders only read them — so sharing the inode is safe.
    """
    dst.unlink(missing_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _is_rumble_403(url: str, exc: Exception) -> bool:
    """True when ``exc`` is a Rumble HTTP 403/Forbidden (Cloudflare challenge)."""
    if "rumble" not in url.lower():
        return False
    text = str(exc).lower()
    return "403" in text or "forbidden" in text


def _flaresolverr_overlay(ydl_opts: dict, url: str) -> dict | None:
    """Solve the Cloudflare challenge via FlareSolverr and return ``ydl_opts`` overlaid with the
    cf_clearance cookiefile + matching User-Agent. Returns None when solving is unavailable/failed.

    Spike-validated variant: keep chrome impersonation AND force the FlareSolverr User-Agent
    (cf_clearance is UA-bound). For Rumble the cf cookiefile replaces any YouTube cookiefile.
    """
    from services.cf_solver import solve

    result = solve(url)
    if result is None:
        return None
    cookiefile, user_agent = result
    overlaid = dict(ydl_opts)
    overlaid["cookiefile"] = cookiefile
    headers = dict(overlaid.get("http_headers") or {})
    headers["User-Agent"] = user_agent
    overlaid["http_headers"] = headers
    return overlaid


def _run_with_rumble_retry(url: str, ydl_opts: dict, operation: Callable):
    """Run ``operation(ydl)`` once; on a Rumble Cloudflare 403, retry once via FlareSolverr.

    ``operation`` takes a ``YoutubeDL`` instance and returns its result (so the same flow runs on
    both the initial opts and the FlareSolverr-overlaid opts). Raises ``RumbleBlockedError`` when
    Rumble is blocked and the FlareSolverr retry is unavailable or also fails. Non-Rumble errors
    propagate unchanged.
    """
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return operation(ydl)
    except yt_dlp.utils.DownloadError as e:
        if not _is_rumble_403(url, e):
            raise
        # Rumble's Cloudflare started rejecting curl_cffi's Chrome TLS fingerprints (every chrome
        # target -> 403 on the page and the embed JSON) while Safari/Firefox pass end to end
        # (2026-09-30). Try those before FlareSolverr, whose cookies don't help against a
        # fingerprint block.
        for target in RUMBLE_IMPERSONATE_FALLBACKS:
            retry_opts = dict(ydl_opts)
            retry_opts["impersonate"] = ImpersonateTarget(target, None, None, None)
            try:
                with yt_dlp.YoutubeDL(retry_opts) as ydl:
                    result = operation(ydl)
                logger.info(f"Rumble 403 обойдён отпечатком {target}")
                return result
            except yt_dlp.utils.DownloadError as e_fp:
                if not _is_rumble_403(url, e_fp):
                    raise
                logger.warning(f"Rumble 403 и с отпечатком {target}")
        overlaid = _flaresolverr_overlay(ydl_opts, url) if settings.flaresolverr_url else None
        if overlaid is None:
            raise RumbleBlockedError(str(e)) from e
        cf_cookiefile = overlaid.get("cookiefile")
        try:
            with yt_dlp.YoutubeDL(overlaid) as ydl:
                return operation(ydl)
        except yt_dlp.utils.DownloadError as e2:
            if _is_rumble_403(url, e2):
                raise RumbleBlockedError(str(e2)) from e2
            raise
        finally:
            # The cf_clearance jar is single-use and mildly sensitive — don't leave it on disk.
            if cf_cookiefile:
                try:
                    os.unlink(cf_cookiefile)
                except OSError:
                    pass


class VideoDownloader:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir

    def _get_ydl_opts(self, job_id: str, progress_callback: Callable | None = None) -> dict:
        output_template = str(self.output_dir / f"{job_id}.%(ext)s")

        def progress_hook(d):
            if d["status"] == "downloading" and progress_callback:
                total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
                downloaded = d.get("downloaded_bytes", 0)
                if total > 0:
                    percent = min(100, int((downloaded / total) * 100))
                    progress_callback(percent)

        ydl_opts = {
            "format": "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "outtmpl": output_template,
            "progress_hooks": [progress_hook],
            "quiet": True,
            "no_warnings": True,
            "extract_flat": False,
            "extractor_args": {
                "youtube": {"skip": ["dash", "hls"]},
            },
            "impersonate": ImpersonateTarget("chrome", None, None, None),
            "concurrent_fragment_downloads": HLS_CONCURRENT_FRAGMENTS,
        }

        cookie_path = Path("storage/cookies.txt")
        if cookie_path.exists():
            ydl_opts["cookiefile"] = str(cookie_path)

        if settings.http_proxy_url:
            ydl_opts["proxy"] = settings.http_proxy_url

        return ydl_opts

    async def download(
        self,
        url: str,
        job_id: str,
        max_duration: int = 3600,
        progress_callback: Callable | None = None,
    ) -> tuple[Path, str | None]:
        loop = asyncio.get_event_loop()

        def _download():
            from services.storage import storage

            # Helper: extract title via yt-dlp without downloading
            def _extract_title():
                try:
                    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
                        info = ydl.extract_info(url, download=False)
                        return info.get("title") if info else None
                except Exception:
                    return None

            # 0) If url is a local file path, copy it directly
            local_path = Path(url)
            if local_path.exists() and local_path.is_file():
                ext = local_path.suffix.lstrip(".") or "mp4"
                target = self.output_dir / f"{job_id}.{ext}"
                shutil.copy2(local_path, target)
                logger.info(f"Video from local path: {local_path} -> {target}")
                return target, None

            url_hash = hashlib.md5(url.encode()).hexdigest()[:12]

            # 1) Check local cache
            for ext in ["mp4", "mkv", "webm", "avi"]:
                cached = self.output_dir / f"{url_hash}.{ext}"
                if cached.exists() and cached.stat().st_size > 0:
                    target = self.output_dir / f"{job_id}.{ext}"
                    _link_or_copy(cached, target)
                    # Reset the age so cleanup_files does not sweep a source a running job reads.
                    os.utime(target)
                    logger.info(f"Video from local cache: {cached}")
                    title = _extract_title()
                    return target, title

            # 2) Check MinIO cache
            if storage.enabled:
                for ext in ["mp4", "mkv", "webm"]:
                    s3_key = f"downloads/{url_hash}.{ext}"
                    target = self.output_dir / f"{job_id}.{ext}"
                    if storage.download(s3_key, target):
                        logger.info(f"Video from MinIO cache: {s3_key}")
                        title = _extract_title()
                        return target, title

            # 3) Download fresh (retries once via FlareSolverr on a Rumble Cloudflare 403)
            ydl_opts = self._get_ydl_opts(job_id, progress_callback)

            def _fetch(ydl):
                info = ydl.extract_info(url, download=False)

                if not info:
                    raise ValueError("Не удалось получить информацию о видео")

                duration = info.get("duration", 0)

                if max_duration > 0 and duration > max_duration:
                    raise ValueError(f"Видео слишком длинное: {duration}с (максимум {max_duration}с)")

                title = info.get("title")
                ydl.download([url])

                for ext in ["mp4", "mkv", "webm", "avi"]:
                    path = self.output_dir / f"{job_id}.{ext}"
                    if path.exists():
                        # Save to local cache
                        cache_path = self.output_dir / f"{url_hash}.{ext}"
                        if not cache_path.exists():
                            # Atomic publish: a concurrent same-URL job never reads a half-copied cache.
                            tmp_cache = self.output_dir / f"{url_hash}.{ext}.{job_id}.tmp"
                            _link_or_copy(path, tmp_cache)
                            tmp_cache.replace(cache_path)
                        # Upload to MinIO cache
                        if storage.enabled:
                            try:
                                storage.upload(path, f"downloads/{url_hash}.{ext}")
                            except Exception as e:
                                logger.warning(f"MinIO cache upload failed: {e}")
                        logger.info(f"Video downloaded: {path}")
                        return path, title

                raise FileNotFoundError("Скачанный файл не найден")

            return _run_with_rumble_retry(url, ydl_opts, _fetch)

        return await loop.run_in_executor(None, _download)

    async def download_audio(
        self,
        url: str,
        job_id: str,
        progress_callback: Callable | None = None,
    ) -> tuple[Path, str | None]:
        """Download only the audio track from a video URL for Whisper transcription."""
        loop = asyncio.get_event_loop()

        def _download():
            from services.storage import storage

            # Helper: extract title via yt-dlp without downloading
            def _extract_title():
                try:
                    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
                        info = ydl.extract_info(url, download=False)
                        return info.get("title") if info else None
                except Exception:
                    return None

            # 0) If url is a local audio file path, copy it directly
            local_path = Path(url)
            if local_path.exists() and local_path.is_file():
                ext = local_path.suffix.lstrip(".") or "m4a"
                target = self.output_dir / f"{job_id}.{ext}"
                shutil.copy2(local_path, target)
                logger.info(f"Audio from local path: {local_path} -> {target}")
                return target, None

            url_hash = hashlib.md5(url.encode()).hexdigest()[:12]

            # 1) Check local cache
            for ext in ["m4a", "mp3", "opus", "ogg", "wav", "webm"]:
                cached = self.output_dir / f"{url_hash}.{ext}"
                if cached.exists() and cached.stat().st_size > 0:
                    target = self.output_dir / f"{job_id}.{ext}"
                    _link_or_copy(cached, target)
                    os.utime(target)
                    logger.info(f"Audio from local cache: {cached}")
                    title = _extract_title()
                    return target, title

            # 2) Check MinIO cache
            if storage.enabled:
                for ext in ["m4a", "mp3", "opus", "ogg", "wav", "webm"]:
                    s3_key = f"downloads/{url_hash}.{ext}"
                    target = self.output_dir / f"{job_id}.{ext}"
                    if storage.download(s3_key, target):
                        logger.info(f"Audio from MinIO cache: {s3_key}")
                        title = _extract_title()
                        return target, title

            # 3) Download fresh audio
            output_template = str(self.output_dir / f"{job_id}.%(ext)s")

            def progress_hook(d):
                if d["status"] == "downloading" and progress_callback:
                    total = d.get("total_bytes") or d.get("total_bytes_estimate", 0)
                    downloaded = d.get("downloaded_bytes", 0)
                    if total > 0:
                        percent = min(100, int((downloaded / total) * 100))
                        progress_callback(percent)

            ydl_opts = {
                "format": "bestaudio/best",
                "outtmpl": output_template,
                "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}],
                "progress_hooks": [progress_hook],
                "quiet": True,
                "no_warnings": True,
                "extract_flat": False,
                "impersonate": ImpersonateTarget("chrome", None, None, None),
                "concurrent_fragment_downloads": HLS_CONCURRENT_FRAGMENTS,
            }

            cookie_path = Path("storage/cookies.txt")
            if cookie_path.exists():
                ydl_opts["cookiefile"] = str(cookie_path)

            def _fetch(ydl):
                info = ydl.extract_info(url, download=False)
                ydl.download([url])
                return info.get("title") if info else None

            # Retries once via FlareSolverr on a Rumble Cloudflare 403 (posts pipeline downloads audio).
            title = _run_with_rumble_retry(url, ydl_opts, _fetch)

            for ext in ["m4a", "mp3", "opus", "ogg", "wav", "webm"]:
                path = self.output_dir / f"{job_id}.{ext}"
                if path.exists():
                    # Save to local cache
                    cache_path = self.output_dir / f"{url_hash}.{ext}"
                    if not cache_path.exists():
                        # Atomic publish: a concurrent same-URL job never reads a half-copied cache.
                        tmp_cache = self.output_dir / f"{url_hash}.{ext}.{job_id}.tmp"
                        _link_or_copy(path, tmp_cache)
                        tmp_cache.replace(cache_path)
                    # Upload to MinIO cache
                    if storage.enabled:
                        try:
                            storage.upload(path, f"downloads/{url_hash}.{ext}")
                        except Exception as e:
                            logger.warning(f"MinIO cache upload failed: {e}")
                    logger.info(f"Audio downloaded: {path}")
                    return path, title

            raise FileNotFoundError("Скачанный аудио файл не найден")

        return await loop.run_in_executor(None, _download)

    async def get_video_info(self, url: str) -> dict:
        loop = asyncio.get_event_loop()

        def _get_info():
            ydl_opts = {
                "quiet": True,
                "impersonate": ImpersonateTarget("chrome", None, None, None),
            }
            cookie_path = Path("storage/cookies.txt")
            if cookie_path.exists():
                ydl_opts["cookiefile"] = str(cookie_path)

            # Retries once via FlareSolverr on a Rumble Cloudflare 403 (backs /video-info
            # and /download-video); falls back to RumbleBlockedError when unavailable.
            return _run_with_rumble_retry(url, ydl_opts, lambda ydl: ydl.extract_info(url, download=False))

        return await loop.run_in_executor(None, _get_info)
