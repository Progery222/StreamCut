"""Tests for descriptions.txt in /jobs/{job_id}/zip and the single-short
/jobs/{job_id}/shorts/{index}/zip endpoint.
"""

from __future__ import annotations

import io
import json
import zipfile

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


def _shorts_payload():
    return [
        {"index": 1, "filename": "short_1_a.mp4", "title": "Title A", "description": "Desc A"},
        {"index": 2, "filename": "short_2_b.mp4", "title": "Title B", "description": "Desc B"},
    ]


def _seed_job_with_local_files(redis, job_id, folder, tmp_path, shorts=None):
    state = {"output_folder_name": folder, "output_root": str(tmp_path / "out"), "status": "done"}
    if shorts is not None:
        state["shorts"] = shorts
    redis.set(f"job:{job_id}:owner", b"guest")
    redis.set(f"job:{job_id}:state", json.dumps(state))

    job_dir = tmp_path / "out" / folder
    job_dir.mkdir(parents=True)
    for short in shorts or []:
        (job_dir / short["filename"]).write_bytes(f"bytes-{short['filename']}".encode())
    return job_dir


# ── GET /jobs/{job_id}/zip — descriptions.txt ──────────────────────────────


def test_job_zip_contains_descriptions_txt_for_every_short(client, _isolate_redis, tmp_path, monkeypatch):
    job_id = "aaaaaaaa-1111-1111-1111-111111111111"
    _seed_job_with_local_files(_isolate_redis, job_id, "MyShorts", tmp_path, shorts=_shorts_payload())

    monkeypatch.setattr(settings, "minio_url", "", raising=False)
    monkeypatch.setattr(settings, "r2_endpoint", "", raising=False)

    resp = client.get(f"/jobs/{job_id}/zip")
    assert resp.status_code == 200
    assert resp.headers["content-length"] == str(len(resp.content))

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert sorted(zf.namelist()) == ["descriptions.txt", "short_1_a.mp4", "short_2_b.mp4"]
        text = zf.read("descriptions.txt").decode("utf-8")

    assert "1. short_1_a.mp4" in text
    assert "Заголовок: Title A" in text
    assert "Описание: Desc A" in text
    assert "2. short_2_b.mp4" in text
    assert "Заголовок: Title B" in text
    assert "Описание: Desc B" in text
    # "1. ..." block must come before "2. ..." — sorted by index.
    assert text.index("1. short_1_a.mp4") < text.index("2. short_2_b.mp4")


def test_job_zip_without_shorts_in_state_has_no_descriptions_txt(client, _isolate_redis, tmp_path, monkeypatch):
    job_id = "aaaaaaaa-2222-2222-2222-222222222222"
    _seed_job_with_local_files(
        _isolate_redis,
        job_id,
        "NoShortsState",
        tmp_path,
        shorts=[{"index": 1, "filename": "short_1.mp4", "title": "T", "description": "D"}],
    )
    # Overwrite state without a "shorts" key at all (e.g. a job created before this feature).
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps({"output_folder_name": "NoShortsState", "output_root": str(tmp_path / "out"), "status": "done"}),
    )

    monkeypatch.setattr(settings, "minio_url", "", raising=False)
    monkeypatch.setattr(settings, "r2_endpoint", "", raising=False)

    resp = client.get(f"/jobs/{job_id}/zip")
    assert resp.status_code == 200

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert zf.namelist() == ["short_1.mp4"]


def test_job_zip_minio_branch_contains_descriptions_txt(client, _isolate_redis, monkeypatch):
    job_id = "aaaaaaaa-3333-3333-3333-333333333333"
    folder = "MinioJobFolder"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps({"output_folder_name": folder, "status": "done", "shorts": _shorts_payload()}),
    )
    # No local job_dir for this job (no output_root, and settings.processed_path/folder
    # doesn't exist), so download_zip must fall through to the MinIO branch.

    monkeypatch.setattr(settings, "minio_url", "https://m.test", raising=False)
    monkeypatch.setattr(settings, "minio_access_key", "AK", raising=False)
    monkeypatch.setattr(settings, "minio_secret_key", "SK", raising=False)
    monkeypatch.setattr(settings, "minio_bucket", "b", raising=False)

    monkeypatch.setattr(
        storage,
        "list_keys",
        lambda prefix: [f"processed/{folder}/short_1_a.mp4", f"processed/{folder}/short_2_b.mp4"],
    )
    monkeypatch.setattr(storage, "download_bytes", lambda key: b"fake-mp4-bytes")

    resp = client.get(f"/jobs/{job_id}/zip")
    assert resp.status_code == 200
    assert resp.headers["content-length"] == str(len(resp.content))

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert sorted(zf.namelist()) == ["descriptions.txt", "short_1_a.mp4", "short_2_b.mp4"]
        text = zf.read("descriptions.txt").decode("utf-8")

    assert "Заголовок: Title A" in text
    assert "Заголовок: Title B" in text


# ── GET /jobs/{job_id}/shorts/{index}/zip ──────────────────────────────────


def test_single_short_zip_contains_exactly_mp4_and_txt(client, _isolate_redis, tmp_path):
    job_id = "bbbbbbbb-1111-1111-1111-111111111111"
    _seed_job_with_local_files(_isolate_redis, job_id, "SingleShortFolder", tmp_path, shorts=_shorts_payload())

    resp = client.get(f"/jobs/{job_id}/shorts/1/zip")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    assert resp.headers["content-length"] == str(len(resp.content))

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert sorted(zf.namelist()) == ["short_1_a.mp4", "short_1_a.txt"]
        assert zf.read("short_1_a.mp4") == b"bytes-short_1_a.mp4"
        text = zf.read("short_1_a.txt").decode("utf-8")

    assert text == "Заголовок: Title A\nОписание: Desc A\n"


def test_single_short_zip_unknown_index_is_404(client, _isolate_redis, tmp_path):
    job_id = "cccccccc-1111-1111-1111-111111111111"
    _seed_job_with_local_files(_isolate_redis, job_id, "SomeFolder", tmp_path, shorts=_shorts_payload())

    resp = client.get(f"/jobs/{job_id}/shorts/99/zip")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Клип не найден"


def test_single_short_zip_falls_back_to_minio_when_no_local_file(client, _isolate_redis, monkeypatch):
    job_id = "eeeeeeee-1111-1111-1111-111111111111"
    folder = "MinioOnlyFolder"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps({"output_folder_name": folder, "status": "done", "shorts": _shorts_payload()}),
    )
    # No local job_dir is created for this job, so the local lookup misses and the endpoint
    # must fall back to MinIO using the same "processed/{folder}/{filename}" key shape as
    # download_zip's list_keys/prefix usage.

    monkeypatch.setattr(settings, "minio_url", "https://m.test", raising=False)
    monkeypatch.setattr(settings, "minio_access_key", "AK", raising=False)
    monkeypatch.setattr(settings, "minio_secret_key", "SK", raising=False)
    monkeypatch.setattr(settings, "minio_bucket", "b", raising=False)

    downloaded_keys: list[str] = []

    def fake_download_bytes(key):
        downloaded_keys.append(key)
        return b"minio-mp4-bytes"

    monkeypatch.setattr(storage, "download_bytes", fake_download_bytes)

    resp = client.get(f"/jobs/{job_id}/shorts/2/zip")
    assert resp.status_code == 200
    assert resp.headers["content-length"] == str(len(resp.content))
    assert downloaded_keys == [f"processed/{folder}/short_2_b.mp4"]

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        assert sorted(zf.namelist()) == ["short_2_b.mp4", "short_2_b.txt"]
        assert zf.read("short_2_b.mp4") == b"minio-mp4-bytes"
        assert zf.read("short_2_b.txt").decode("utf-8") == "Заголовок: Title B\nОписание: Desc B\n"


def test_single_short_zip_404_when_file_unavailable_anywhere(client, _isolate_redis, monkeypatch):
    job_id = "ffffffff-1111-1111-1111-111111111111"
    folder = "NowhereFolder"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps({"output_folder_name": folder, "status": "done", "shorts": _shorts_payload()}),
    )

    monkeypatch.setattr(settings, "minio_url", "", raising=False)
    monkeypatch.setattr(settings, "r2_endpoint", "", raising=False)

    resp = client.get(f"/jobs/{job_id}/shorts/1/zip")
    assert resp.status_code == 404
    assert resp.json()["detail"] == "Файл не найден"


def test_single_short_zip_403_for_another_users_job(client, _isolate_redis, tmp_path):
    job_id = "d0d0d0d0-1111-1111-1111-111111111111"
    _seed_job_with_local_files(_isolate_redis, job_id, "OtherUsersFolder", tmp_path, shorts=_shorts_payload())
    _isolate_redis.set(f"job:{job_id}:owner", b"alice")  # not "guest", the default test user

    resp = client.get(f"/jobs/{job_id}/shorts/1/zip")
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Нет доступа"


@pytest.mark.parametrize("hostile_filename", ["../x.mp4", "..", "a\\b.mp4", "."])
def test_single_short_zip_hostile_filename_is_404_not_500(
    client, _isolate_redis, tmp_path, monkeypatch, hostile_filename
):
    """A filename that doesn't match worker._safe_filename's output shape must 404, never
    500, and must never be used to look outside job_dir. ".." in particular used to pass
    the old "keep only Path(...).name" guard, since PurePosixPath("..").name == ".." (it
    is NOT collapsed to "" the way "." is) — the regex fullmatch is the real guard now.
    "../x.mp4" collapses to the otherwise-valid basename "x.mp4" via Path(...).name and so
    is the one case here that reaches the MinIO branch; disable it so this test can never
    depend on (or hit) a real MinIO endpoint from the ambient environment.
    """
    job_id = "e0e0e0e0-1111-1111-1111-111111111111"
    folder = "HostileFolder"
    _isolate_redis.set(f"job:{job_id}:owner", b"guest")
    _isolate_redis.set(
        f"job:{job_id}:state",
        json.dumps(
            {
                "output_folder_name": folder,
                "output_root": str(tmp_path / "out"),
                "status": "done",
                "shorts": [{"index": 1, "filename": hostile_filename, "title": "T", "description": "D"}],
            }
        ),
    )
    (tmp_path / "out" / folder).mkdir(parents=True)

    monkeypatch.setattr(settings, "minio_url", "", raising=False)
    monkeypatch.setattr(settings, "r2_endpoint", "", raising=False)

    resp = client.get(f"/jobs/{job_id}/shorts/1/zip")

    assert resp.status_code == 404
    assert resp.json()["detail"] == "Файл не найден"
