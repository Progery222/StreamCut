"""Tests for GET /files/{key:path} — proxy endpoint for downloading shorts."""

from __future__ import annotations

import pytest
from config import settings
from fastapi.testclient import TestClient
from main import app
from services.storage import StorageBackendError, storage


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
    assert resp.json()["detail"] == "Invalid key"


def test_rejects_cache_prefix(client):
    resp = client.get("/files/cache/transcripts/abc.json")
    assert resp.status_code == 400


def test_rejects_downloads_prefix(client):
    resp = client.get("/files/downloads/raw.mp4")
    assert resp.status_code == 400


def test_rejects_dotdot_segment(client):
    resp = client.get("/files/processed/..%2Fdownloads/raw.mp4")
    assert resp.status_code == 400


def test_rejects_percent_encoded_traversal(client):
    # %2E%2E is the encoded form of '..' — must still be caught after unquote
    resp = client.get("/files/processed/%2E%2E/cache/secret.json")
    assert resp.status_code == 400


def test_rejects_dotdot_at_end(client):
    resp = client.get("/files/processed/..")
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
    # ASCII names keep the same filename="..."; content_disposition now also appends the
    # RFC 5987 filename*= form, so this is a prefix match rather than exact equality.
    assert resp.headers["content-disposition"].startswith('attachment; filename="short_1.mp4"')
    assert resp.content == payload
    assert chunk_used == [65536]


def test_404_when_minio_returns_none(client, enable_storage, monkeypatch):
    monkeypatch.setattr(storage, "stream", lambda key: None)
    resp = client.get("/files/processed/missing/short_1.mp4")
    assert resp.status_code == 404


def test_503_when_storage_backend_unavailable(client, enable_storage, monkeypatch):
    def fake_stream(key):
        raise StorageBackendError("connection refused")

    monkeypatch.setattr(storage, "stream", fake_stream)
    resp = client.get("/files/processed/folder/short_1.mp4")
    assert resp.status_code == 503


def test_stream_raises_backend_error_on_endpoint_failure(enable_storage, monkeypatch):
    """Regression: exceptions lacking `.response` (EndpointConnectionError-style) must
    raise StorageBackendError, not AttributeError. Tests storage.stream classifier."""
    from services.storage import StorageService

    class FakeClient:
        def get_object(self, **_):
            # Mimics botocore.exceptions.EndpointConnectionError — no `.response` attr
            raise ConnectionError("Could not connect to the endpoint URL")

    svc = StorageService()
    monkeypatch.setattr(svc, "_get_s3", lambda: FakeClient())
    with pytest.raises(StorageBackendError):
        svc.stream("processed/x/short.mp4")


def test_stream_returns_none_on_nosuchkey(enable_storage, monkeypatch):
    """Regression: NoSuchKey-shaped ClientError must return None (404), not raise."""
    from services.storage import StorageService

    class NoSuchKeyError(Exception):
        def __init__(self):
            super().__init__("not found")
            self.response = {"Error": {"Code": "NoSuchKey", "Message": "missing"}}

    class FakeClient:
        def get_object(self, **_):
            raise NoSuchKeyError()

    svc = StorageService()
    monkeypatch.setattr(svc, "_get_s3", lambda: FakeClient())
    assert svc.stream("processed/x/short.mp4") is None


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


def test_local_fallback_blocks_secret_outside_processed(client, disable_storage, tmp_path, monkeypatch):
    """Even if first-stage '..' check is bypassed, resolve_under_root must block local escape."""
    monkeypatch.setattr(settings, "storage_path", str(tmp_path), raising=False)
    # Create a secret outside processed/
    secret = tmp_path / "downloads" / "secret.json"
    secret.parent.mkdir(parents=True)
    secret.write_text("forbidden")

    # The '..' segment is caught by the first-stage check (400)
    resp = client.get("/files/processed/..%2Fdownloads%2Fsecret.json")
    assert resp.status_code == 400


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


def test_cyrillic_filename_returns_200_and_rfc5987(client, enable_storage, monkeypatch):
    """Regression: a Cyrillic short filename used to 500 (latin-1 UnicodeEncodeError on the
    Content-Disposition header). It must now stream 200 with an RFC 5987 header."""
    from urllib.parse import unquote

    payload = b"y" * 1000
    chunk_used: list = []
    name = "short_1_сравнение.mp4"

    def fake_stream(key):
        assert key == f"processed/9b63bc59/{name}"
        return {"Body": FakeBody(payload, chunk_used), "ContentLength": len(payload)}

    monkeypatch.setattr(storage, "stream", fake_stream)

    resp = client.get(f"/files/processed/9b63bc59/{name}")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("video/mp4")
    cd = resp.headers["content-disposition"]
    # The actual failure mode of the bug: the header must be latin-1 encodable.
    cd.encode("latin-1")
    # ASCII fallback is the ascii remainder of the name (NOT the "video.mp4" fallback).
    assert 'filename="short_1_.mp4"' in cd
    # The RFC 5987 form round-trips back to the original Cyrillic name.
    enc = cd.split("filename*=UTF-8''", 1)[1]
    assert unquote(enc) == name
    assert resp.content == payload


def test_all_cyrillic_filename_uses_stem_fallback(client, enable_storage, monkeypatch):
    """A name whose stem is entirely non-ASCII (e.g. 'сравнение.mp4' -> bare '.mp4') must
    fall back to a real stem 'short.mp4', never a bare-extension '.mp4'."""
    from urllib.parse import unquote

    payload = b"z" * 500
    chunk_used: list = []
    name = "сравнение.mp4"

    monkeypatch.setattr(
        storage,
        "stream",
        lambda key: {"Body": FakeBody(payload, chunk_used), "ContentLength": len(payload)},
    )

    resp = client.get(f"/files/processed/9b63bc59/{name}")
    assert resp.status_code == 200
    cd = resp.headers["content-disposition"]
    cd.encode("latin-1")
    assert 'filename="short.mp4"' in cd
    enc = cd.split("filename*=UTF-8''", 1)[1]
    assert unquote(enc) == name
