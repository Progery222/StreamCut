"""The download cache must not keep a second full copy of every source video on disk.

Each job file (``<job_id>.mp4``) and its URL cache entry (``<md5(url)[:12]>.mp4``) are hard
links to the same inode. On 2026-11-23 the copies filled by01's root disk (14 pairs, ~51 GB).
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil

import pytest
from services.downloader import VideoDownloader
from services.storage import StorageService

URL = "https://www.youtube.com/watch?v=abc123"
URL_HASH = hashlib.md5(URL.encode()).hexdigest()[:12]


@pytest.fixture(autouse=True)
def _no_minio(monkeypatch):
    monkeypatch.setattr(StorageService, "enabled", property(lambda self: False))


def _fake_ydl_factory(payload: bytes = b"video-bytes"):
    class _FakeYDL:
        def __init__(self, opts):
            self.outtmpl = opts.get("outtmpl", "")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=False):
            return {"title": "t", "duration": 10}

        def download(self, urls):
            with open(self.outtmpl.replace("%(ext)s", "mp4"), "wb") as f:
                f.write(payload)

    return _FakeYDL


def test_fresh_download_cache_is_hard_link_of_job_file(monkeypatch, tmp_path):
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _fake_ydl_factory())
    path, title = asyncio.run(VideoDownloader(tmp_path).download(URL, "job1"))

    cache = tmp_path / f"{URL_HASH}.mp4"
    assert path == tmp_path / "job1.mp4"
    assert title == "t"
    assert cache.read_bytes() == b"video-bytes"
    assert os.path.samefile(path, cache)
    assert not list(tmp_path.glob("*.tmp"))


def test_cache_hit_links_job_file_and_refreshes_age(monkeypatch, tmp_path):
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _fake_ydl_factory())
    cache = tmp_path / f"{URL_HASH}.mp4"
    cache.write_bytes(b"cached")
    os.utime(cache, (1_000_000, 1_000_000))

    path, _ = asyncio.run(VideoDownloader(tmp_path).download(URL, "job2"))

    assert path == tmp_path / "job2.mp4"
    assert os.path.samefile(path, cache)
    # A reused source must not be swept by the age-based cleanup_files mid-job.
    assert cache.stat().st_mtime > 1_000_000


def test_falls_back_to_copy_when_hard_link_fails(monkeypatch, tmp_path):
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _fake_ydl_factory())

    def _no_link(src, dst):
        raise OSError("hard links not supported")

    monkeypatch.setattr("services.downloader.os.link", _no_link)
    path, _ = asyncio.run(VideoDownloader(tmp_path).download(URL, "job3"))

    cache = tmp_path / f"{URL_HASH}.mp4"
    assert cache.read_bytes() == path.read_bytes() == b"video-bytes"
    assert not os.path.samefile(path, cache)


def test_audio_fresh_download_cache_is_hard_link(monkeypatch, tmp_path):
    class _FakeAudioYDL(_fake_ydl_factory()):
        def download(self, urls):
            with open(self.outtmpl.replace("%(ext)s", "m4a"), "wb") as f:
                f.write(b"audio")

    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _FakeAudioYDL)
    path, _ = asyncio.run(VideoDownloader(tmp_path).download_audio(URL, "job4"))

    assert os.path.samefile(path, tmp_path / f"{URL_HASH}.m4a")


def test_relink_over_existing_job_file(monkeypatch, tmp_path):
    """A retried job id must not fail because its earlier job file is still there."""
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _fake_ydl_factory())
    cache = tmp_path / f"{URL_HASH}.mp4"
    cache.write_bytes(b"cached")
    shutil.copy2(cache, tmp_path / "job5.mp4")

    path, _ = asyncio.run(VideoDownloader(tmp_path).download(URL, "job5"))

    assert os.path.samefile(path, cache)
