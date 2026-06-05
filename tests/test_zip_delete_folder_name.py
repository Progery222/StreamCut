"""Tests for ZIP + delete endpoints honoring custom output_folder_name from Redis state.

Bug: previously /jobs/{job_id}/zip and DELETE /jobs/{job_id} hard-coded job_id as
the MinIO/local folder, but worker uploads under output_folder_name (safe_filename
of the source video for local-batch jobs). The mismatch caused ZIP to 404 and
delete to silently leak storage.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from config import settings
from fastapi.testclient import TestClient
from main import app, job_service, redis_client
from services.storage import storage


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def _isolate_redis(monkeypatch):
    """Stub Redis with an in-memory dict so tests don't touch real Redis."""

    class FakeRedis:
        def __init__(self):
            self.data: dict[str, bytes] = {}

        def get(self, key):
            return self.data.get(key)

        def set(self, key, value):
            self.data[key] = value.encode() if isinstance(value, str) else value

        def setex(self, key, _ttl, value):
            self.data[key] = value.encode() if isinstance(value, str) else value

        def delete(self, *keys):
            for k in keys:
                self.data.pop(k, None)

        def srem(self, _key, *_values):
            return 0

        def scan_iter(self, _pattern):
            return iter([])

    fake = FakeRedis()
    monkeypatch.setattr(job_service, "redis", fake, raising=False)
    monkeypatch.setattr("main.redis_client", fake, raising=False)
    return fake


# ── JobService.get_job_storage_paths ──────────────────────────────────────


def test_storage_paths_default_to_job_id_when_state_missing():
    job_id = "11111111-1111-1111-1111-111111111111"
    local_dir, prefix = job_service.get_job_storage_paths(job_id)
    assert local_dir == settings.processed_path / job_id
    assert prefix == f"processed/{job_id}/"


def test_storage_paths_use_output_folder_name_from_state(_isolate_redis):
    job_id = "22222222-2222-2222-2222-222222222222"
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps({"output_folder_name": "20211217_My_Video", "status": "done"}),
    )

    local_dir, prefix = job_service.get_job_storage_paths(job_id)
    assert local_dir == settings.processed_path / "20211217_My_Video"
    assert prefix == "processed/20211217_My_Video/"


def test_storage_paths_use_custom_output_root_from_state(_isolate_redis, tmp_path):
    job_id = "33333333-3333-3333-3333-333333333333"
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps(
            {
                "output_folder_name": "MyFile",
                "output_root": str(tmp_path / "custom_out"),
                "status": "done",
            }
        ),
    )

    local_dir, prefix = job_service.get_job_storage_paths(job_id)
    assert local_dir == tmp_path / "custom_out" / "MyFile"
    assert prefix == "processed/MyFile/"


def test_storage_paths_handles_corrupt_state(_isolate_redis):
    job_id = "44444444-4444-4444-4444-444444444444"
    _isolate_redis.set(f"job:{job_id}:state", b"{not valid json")

    local_dir, prefix = job_service.get_job_storage_paths(job_id)
    # Corrupt state falls through to defaults
    assert local_dir == settings.processed_path / job_id
    assert prefix == f"processed/{job_id}/"


@pytest.mark.parametrize(
    "tainted_name",
    ["../etc/passwd", "..", "evil/../escape", "windows\\.\\sep", "a/b/c"],
)
def test_storage_paths_rejects_path_traversal_in_folder_name(_isolate_redis, tainted_name):
    """Defense-in-depth: if a future code path writes unsanitized output_folder_name
    to state, the helper must fall back to job_id, not propagate the traversal."""
    job_id = "44ab44ab-44ab-44ab-44ab-44ab44ab44ab"
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps({"output_folder_name": tainted_name, "status": "done"}),
    )

    local_dir, prefix = job_service.get_job_storage_paths(job_id)
    assert local_dir == settings.processed_path / job_id
    assert prefix == f"processed/{job_id}/"


# ── /jobs/{job_id}/zip endpoint ────────────────────────────────────────────


def test_zip_uses_folder_name_when_minio_enabled(client, _isolate_redis, monkeypatch):
    """The previous bug: ZIP looked under processed/{job_id}/ in MinIO, but worker
    uploads to processed/{folder_name}/. Verify the fix uses folder_name."""
    job_id = "55555555-5555-5555-5555-555555555555"
    folder = "20211217_The_True_History"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps({"output_folder_name": folder, "status": "done"}),
    )

    monkeypatch.setattr(settings, "minio_url", "https://m.test", raising=False)
    monkeypatch.setattr(settings, "minio_access_key", "AK", raising=False)
    monkeypatch.setattr(settings, "minio_secret_key", "SK", raising=False)
    monkeypatch.setattr(settings, "minio_bucket", "b", raising=False)

    list_calls: list[str] = []

    def fake_list_keys(prefix):
        list_calls.append(prefix)
        return [f"processed/{folder}/short_1.mp4", f"processed/{folder}/short_2.mp4"]

    monkeypatch.setattr(storage, "list_keys", fake_list_keys)
    monkeypatch.setattr(storage, "download_bytes", lambda k: b"fake-mp4-bytes")

    resp = client.get(f"/jobs/{job_id}/zip")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    # The fix: prefix must use folder_name, NOT job_id
    assert list_calls == [f"processed/{folder}/"]
    assert f"processed/{job_id}/" not in list_calls
    # Sanity: it returns a real zip with two entries
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert sorted(zf.namelist()) == ["short_1.mp4", "short_2.mp4"]


def test_zip_404_when_no_files_anywhere(client, _isolate_redis, monkeypatch):
    job_id = "66666666-6666-6666-6666-666666666666"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")

    monkeypatch.setattr(settings, "minio_url", "", raising=False)
    monkeypatch.setattr(settings, "r2_endpoint", "", raising=False)

    resp = client.get(f"/jobs/{job_id}/zip")
    assert resp.status_code == 404


def test_zip_falls_back_to_local_files(client, _isolate_redis, tmp_path, monkeypatch):
    job_id = "77777777-7777-7777-7777-777777777777"
    folder = "MyLocalShortsFolder"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps(
            {
                "output_folder_name": folder,
                "output_root": str(tmp_path / "out"),
                "status": "done",
            }
        ),
    )

    job_dir = tmp_path / "out" / folder
    job_dir.mkdir(parents=True)
    (job_dir / "short_1.mp4").write_bytes(b"local-1")
    (job_dir / "short_2.mp4").write_bytes(b"local-2")
    (job_dir / "ignore.txt").write_text("not mp4")

    monkeypatch.setattr(settings, "minio_url", "", raising=False)
    monkeypatch.setattr(settings, "r2_endpoint", "", raising=False)

    resp = client.get(f"/jobs/{job_id}/zip")
    assert resp.status_code == 200
    import io
    import zipfile

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        names = sorted(zf.namelist())
        assert names == ["short_1.mp4", "short_2.mp4"]


# ── DELETE /jobs/{job_id} ──────────────────────────────────────────────────


def test_delete_uses_folder_name_for_minio_prefix(client, _isolate_redis, monkeypatch):
    job_id = "88888888-8888-8888-8888-888888888888"
    folder = "ImportantFolder"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps({"output_folder_name": folder, "status": "done"}),
    )

    monkeypatch.setattr(settings, "minio_url", "https://m.test", raising=False)
    monkeypatch.setattr(settings, "minio_access_key", "AK", raising=False)
    monkeypatch.setattr(settings, "minio_secret_key", "SK", raising=False)
    monkeypatch.setattr(settings, "minio_bucket", "b", raising=False)

    deleted_prefixes: list[str] = []
    monkeypatch.setattr(storage, "delete_prefix", lambda p: deleted_prefixes.append(p) or 1)

    resp = client.delete(f"/jobs/{job_id}")
    assert resp.status_code == 200
    # The fix: must delete the folder_name prefix, NOT the job_id prefix
    assert deleted_prefixes == [f"processed/{folder}/"]
    # Job state cleared
    assert _isolate_redis.get(f"job:{job_id}:state") is None


def test_delete_cleans_local_dir_with_custom_root(client, _isolate_redis, tmp_path, monkeypatch):
    job_id = "99999999-9999-9999-9999-999999999999"
    folder = "CleanMe"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps(
            {
                "output_folder_name": folder,
                "output_root": str(tmp_path / "custom"),
                "status": "done",
            }
        ),
    )

    job_dir = tmp_path / "custom" / folder
    job_dir.mkdir(parents=True)
    (job_dir / "short_1.mp4").write_bytes(b"x")
    assert job_dir.exists()

    monkeypatch.setattr(settings, "minio_url", "", raising=False)
    monkeypatch.setattr(settings, "r2_endpoint", "", raising=False)

    resp = client.delete(f"/jobs/{job_id}")
    assert resp.status_code == 200
    assert not job_dir.exists()
