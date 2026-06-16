"""Etap C: /video-info and /download-video surface a clean Russian message (HTTP 422)
instead of a raw yt-dlp 403 string when Rumble is Cloudflare-blocked."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from main import _video_rate_limit, app
from services.downloader import RumbleBlockedError
from worker import RUMBLE_BLOCKED_MSG

RUMBLE_URL = "https://rumble.com/v7bcv28-they-lie-you-suffer-wake-up-world.html"


@pytest.fixture
def client():
    # The rate-limit dependency needs a live Redis; bypass it so we exercise the handler.
    app.dependency_overrides[_video_rate_limit] = lambda: None
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_video_info_rumble_blocked_returns_422_russian(client, monkeypatch):
    async def boom(self, url):
        raise RumbleBlockedError("403")

    monkeypatch.setattr("services.downloader.VideoDownloader.get_video_info", boom)
    resp = client.get("/video-info", params={"url": RUMBLE_URL})
    assert resp.status_code == 422
    assert resp.json()["detail"] == RUMBLE_BLOCKED_MSG


def test_download_video_rumble_blocked_returns_422_russian(client, monkeypatch):
    # download_video calls get_video_info first; a block there must yield the clean message,
    # not the bare `except Exception -> 400 str(e)` raw yt-dlp text.
    async def boom(self, url):
        raise RumbleBlockedError("403")

    monkeypatch.setattr("services.downloader.VideoDownloader.get_video_info", boom)
    resp = client.get("/download-video", params={"url": RUMBLE_URL})
    assert resp.status_code == 422
    assert resp.json()["detail"] == RUMBLE_BLOCKED_MSG
