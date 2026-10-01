"""Etap C: Rumble Cloudflare 403 is converted to a clean RumbleBlockedError."""

from __future__ import annotations

import asyncio

import pytest
import yt_dlp
from services.downloader import (
    RumbleBlockedError,
    VideoDownloader,
    _is_rumble_403,
)

RUMBLE_URL = "https://rumble.com/v7bcv28-they-lie-you-suffer-wake-up-world.html"
YT_URL = "https://www.youtube.com/watch?v=abc123"
ERR_403 = "ERROR: [Rumble] x: Unable to download webpage: HTTP Error 403: Forbidden"


def test_is_rumble_403_true_for_rumble_403():
    assert _is_rumble_403(RUMBLE_URL, yt_dlp.utils.DownloadError(ERR_403))


def test_is_rumble_403_false_for_youtube_403():
    # YouTube must keep its own handling (see commit 90e7bde) — never coerced to a Rumble error.
    assert not _is_rumble_403(YT_URL, yt_dlp.utils.DownloadError(ERR_403))


def test_is_rumble_403_false_for_non_403_rumble_error():
    assert not _is_rumble_403(RUMBLE_URL, yt_dlp.utils.DownloadError("Video unavailable"))


class _FakeYDL:
    """Stand-in for yt_dlp.YoutubeDL whose extract_info raises a Cloudflare 403."""

    def __init__(self, opts):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=False):
        raise yt_dlp.utils.DownloadError(ERR_403)


def test_get_video_info_rumble_403_raises_blocked(monkeypatch, tmp_path):
    """The guard is wired into the real get_video_info call path."""
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _FakeYDL)
    dl = VideoDownloader(tmp_path)
    with pytest.raises(RumbleBlockedError):
        asyncio.run(dl.get_video_info(RUMBLE_URL))


def test_get_video_info_youtube_403_raises_downloaderror(monkeypatch, tmp_path):
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _FakeYDL)
    dl = VideoDownloader(tmp_path)
    with pytest.raises(yt_dlp.utils.DownloadError):
        asyncio.run(dl.get_video_info(YT_URL))


# ── Etap B: FlareSolverr retry overlay ────────────────────────────────────────

from config import settings  # noqa: E402
from services.downloader import _flaresolverr_overlay, _run_with_rumble_retry  # noqa: E402


def test_flaresolverr_overlay_sets_cookiefile_and_ua(monkeypatch):
    monkeypatch.setattr("services.cf_solver.solve", lambda url: ("/tmp/cf.txt", "UA-FS"))
    base = {"quiet": True, "impersonate": object(), "http_headers": {"Accept": "*/*"}}
    overlaid = _flaresolverr_overlay(base, RUMBLE_URL)
    assert overlaid["cookiefile"] == "/tmp/cf.txt"
    assert overlaid["http_headers"]["User-Agent"] == "UA-FS"
    assert overlaid["http_headers"]["Accept"] == "*/*"  # existing headers preserved
    assert overlaid["impersonate"] is base["impersonate"]  # chrome impersonation kept
    assert "cookiefile" not in base  # original opts not mutated


def test_flaresolverr_overlay_none_when_solve_fails(monkeypatch):
    monkeypatch.setattr("services.cf_solver.solve", lambda url: None)
    assert _flaresolverr_overlay({"quiet": True}, RUMBLE_URL) is None


def _make_fake_ydl(cf_path, seen):
    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts
            seen.append(opts)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=False):
            # Succeeds only once the cf_clearance cookiefile is present (i.e. after retry).
            if self.opts.get("cookiefile") == cf_path:
                return {"title": "THEY LIE", "id": "x", "formats": [1]}
            raise yt_dlp.utils.DownloadError(ERR_403)

    return FakeYDL


def test_run_with_rumble_retry_solves_then_succeeds(monkeypatch, tmp_path):
    cf = tmp_path / "cf.txt"
    cf.write_text("# Netscape HTTP Cookie File\n")
    monkeypatch.setattr(settings, "flaresolverr_url", "http://fs:8191/v1", raising=False)
    monkeypatch.setattr("services.cf_solver.solve", lambda url: (str(cf), "UA-FS"))
    seen: list = []
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _make_fake_ydl(str(cf), seen))

    out = _run_with_rumble_retry(RUMBLE_URL, {"quiet": True}, lambda ydl: ydl.extract_info(RUMBLE_URL, download=False))
    assert out["title"] == "THEY LIE"
    assert len(seen) == 4  # chrome, safari, firefox all 403; FlareSolverr cookies succeed
    assert seen[3]["cookiefile"] == str(cf)
    assert seen[3]["http_headers"]["User-Agent"] == "UA-FS"


def test_run_with_rumble_retry_blocked_when_flaresolverr_disabled(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "flaresolverr_url", "", raising=False)
    seen: list = []
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _make_fake_ydl("never", seen))
    with pytest.raises(RumbleBlockedError):
        _run_with_rumble_retry(RUMBLE_URL, {"quiet": True}, lambda ydl: ydl.extract_info(RUMBLE_URL, download=False))
    assert len(seen) == 3  # default + safari + firefox fingerprints, no FlareSolverr retry


def test_run_with_rumble_retry_blocked_when_solve_returns_none(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "flaresolverr_url", "http://fs:8191/v1", raising=False)
    monkeypatch.setattr("services.cf_solver.solve", lambda url: None)
    seen: list = []
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _make_fake_ydl("never", seen))
    with pytest.raises(RumbleBlockedError):
        _run_with_rumble_retry(RUMBLE_URL, {"quiet": True}, lambda ydl: ydl.extract_info(RUMBLE_URL, download=False))


def test_run_with_rumble_retry_passthrough_youtube_403(monkeypatch):
    # A non-Rumble 403 is never coerced to RumbleBlockedError and never triggers FlareSolverr.
    monkeypatch.setattr(settings, "flaresolverr_url", "http://fs:8191/v1", raising=False)
    seen: list = []
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _make_fake_ydl("never", seen))
    with pytest.raises(yt_dlp.utils.DownloadError):
        _run_with_rumble_retry(YT_URL, {"quiet": True}, lambda ydl: ydl.extract_info(YT_URL, download=False))
    assert len(seen) == 1


# ── Fingerprint fallback (2026-09-30: Rumble rejects curl_cffi Chrome TLS) ────


def test_rumble_403_retries_with_safari_before_flaresolverr(monkeypatch):
    seen = []

    class FingerprintYDL:
        def __init__(self, opts):
            self.target = getattr(opts.get("impersonate"), "client", None)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def operation(ydl):
        seen.append(ydl.target)
        if ydl.target != "safari":
            raise yt_dlp.utils.DownloadError(ERR_403)
        return "ok"

    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", FingerprintYDL)
    monkeypatch.setattr("services.cf_solver.solve", lambda url: pytest.fail("FlareSolverr must not be needed"))
    opts = {"impersonate": yt_dlp.networking.impersonate.ImpersonateTarget("chrome", None, None, None)}
    assert _run_with_rumble_retry(RUMBLE_URL, opts, operation) == "ok"
    assert seen == ["chrome", "safari"]


def test_rumble_403_on_every_fingerprint_still_raises_blocked(monkeypatch):
    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", _FakeYDL)
    monkeypatch.setattr(settings, "flaresolverr_url", "", raising=False)
    with pytest.raises(RumbleBlockedError):
        _run_with_rumble_retry(RUMBLE_URL, {}, lambda ydl: ydl.extract_info(RUMBLE_URL))


def test_youtube_403_does_not_try_fingerprints(monkeypatch):
    calls = []

    class CountingYDL(_FakeYDL):
        def __init__(self, opts):
            calls.append(opts.get("impersonate"))

    monkeypatch.setattr("services.downloader.yt_dlp.YoutubeDL", CountingYDL)
    with pytest.raises(yt_dlp.utils.DownloadError):
        _run_with_rumble_retry(YT_URL, {}, lambda ydl: ydl.extract_info(YT_URL))
    assert len(calls) == 1


def test_video_download_opts_fetch_hls_fragments_in_parallel(tmp_path):
    from services.downloader import HLS_CONCURRENT_FRAGMENTS

    opts = VideoDownloader(tmp_path)._get_ydl_opts("job1")
    assert HLS_CONCURRENT_FRAGMENTS > 1
    assert opts["concurrent_fragment_downloads"] == HLS_CONCURRENT_FRAGMENTS
