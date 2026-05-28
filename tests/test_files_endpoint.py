"""Tests for GET /files/{key:path} — proxy endpoint for downloading shorts."""

from __future__ import annotations

import pytest
from config import settings
from fastapi.testclient import TestClient
from main import app
from services.storage import storage


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def enable_storage(monkeypatch):
    monkeypatch.setattr(settings, "minio_url", "https://minio.test:9000", raising=False)
    monkeypatch.setattr(settings, "minio_access_key", "AK", raising=False)
    monkeypatch.setattr(settings, "minio_secret_key", "SK", raising=False)
    monkeypatch.setattr(settings, "minio_bucket", "atome-videos", raising=False)


@pytest.fixture
def disable_storage(monkeypatch):
    monkeypatch.setattr(settings, "minio_url", "", raising=False)
    monkeypatch.setattr(settings, "r2_endpoint", "", raising=False)


class FakeBody:
    def __init__(self, data: bytes, chunk_size_used: list):
        self._data = data
        self._chunk_size_used = chunk_size_used

    def iter_chunks(self, chunk_size):
        self._chunk_size_used.append(chunk_size)
        for i in range(0, len(self._data), chunk_size):
            yield self._data[i : i + chunk_size]


def test_rejects_non_processed_prefix(client):
    resp = client.get("/files/footage_library/gta/x.mp4")
    assert resp.status_code == 400
    assert "processed/" in resp.json()["detail"]


def test_rejects_cache_prefix(client):
    resp = client.get("/files/cache/transcripts/abc.json")
    assert resp.status_code == 400


def test_rejects_downloads_prefix(client):
    resp = client.get("/files/downloads/raw.mp4")
    assert resp.status_code == 400


def test_streams_minio_when_enabled(client, enable_storage, monkeypatch):
    payload = b"x" * 200_000
    chunk_used: list = []

    def fake_stream(key):
        assert key == "processed/test-folder/short_1.mp4"
        return {"Body": FakeBody(payload, chunk_used), "ContentLength": len(payload)}

    monkeypatch.setattr(storage, "stream", fake_stream)

    resp = client.get("/files/processed/test-folder/short_1.mp4")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("video/mp4")
    assert resp.headers["content-length"] == str(len(payload))
    assert resp.headers["content-disposition"] == 'attachment; filename="short_1.mp4"'
    assert resp.content == payload
    assert chunk_used == [65536]


def test_404_when_minio_returns_none(client, enable_storage, monkeypatch):
    monkeypatch.setattr(storage, "stream", lambda key: None)
    resp = client.get("/files/processed/missing/short_1.mp4")
    assert resp.status_code == 404


def test_falls_back_to_local_when_minio_disabled(client, disable_storage, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_path", str(tmp_path), raising=False)
    processed = tmp_path / "processed"
    folder = processed / "my-folder"
    folder.mkdir(parents=True)
    target = folder / "short_1.mp4"
    target.write_bytes(b"local-bytes")

    resp = client.get("/files/processed/my-folder/short_1.mp4")
    assert resp.status_code == 200
    assert resp.content == b"local-bytes"
    assert resp.headers["content-type"].startswith("video/mp4")


def test_local_fallback_404_for_missing(client, disable_storage, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_path", str(tmp_path), raising=False)
    resp = client.get("/files/processed/nope/short_1.mp4")
    assert resp.status_code == 404


def test_url_encoded_key_is_decoded(client, enable_storage, monkeypatch):
    payload = b"data"
    chunk_used: list = []

    def fake_stream(key):
        # Должно расшифровать %20 → пробел
        assert key == "processed/folder with space/short.mp4"
        return {"Body": FakeBody(payload, chunk_used), "ContentLength": len(payload)}

    monkeypatch.setattr(storage, "stream", fake_stream)
    resp = client.get("/files/processed/folder%20with%20space/short.mp4")
    assert resp.status_code == 200


def test_non_mp4_uses_octet_stream(client, enable_storage, monkeypatch):
    payload = b"data"
    chunk_used: list = []
    monkeypatch.setattr(
        storage,
        "stream",
        lambda key: {"Body": FakeBody(payload, chunk_used), "ContentLength": len(payload)},
    )
    resp = client.get("/files/processed/x/manifest.json")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/octet-stream")
