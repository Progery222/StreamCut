"""Storage-full detection + StorageFullError raising on upload/upload_bytes."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from config import settings
from services.storage import StorageFullError, StorageService, _is_storage_full


def test_is_storage_full_by_response_code():
    exc = Exception("boom")
    exc.response = {"Error": {"Code": "XMinioStorageFull"}}
    assert _is_storage_full(exc) is True


def test_is_storage_full_by_quota_code():
    exc = Exception("boom")
    exc.response = {"Error": {"Code": "QuotaExceeded"}}
    assert _is_storage_full(exc) is True


def test_is_storage_full_by_message_marker():
    # boto3 S3UploadFailedError has NO .response — the code lives only in the message.
    exc = Exception("Failed: storage backend has reached its minimum free drive threshold")
    assert _is_storage_full(exc) is True


def test_is_storage_full_no_space_marker():
    assert _is_storage_full(OSError("No space left on device")) is True


def test_is_storage_full_false_for_other_errors():
    exc = Exception("connection reset")
    exc.response = {"Error": {"Code": "AccessDenied"}}
    assert _is_storage_full(exc) is False


def test_is_storage_full_false_plain_error():
    assert _is_storage_full(Exception("some unrelated failure")) is False


@pytest.fixture
def enabled_storage(monkeypatch):
    monkeypatch.setattr(settings, "minio_url", "https://minio.test:9000", raising=False)
    monkeypatch.setattr(settings, "minio_access_key", "AK", raising=False)
    monkeypatch.setattr(settings, "minio_secret_key", "SK", raising=False)
    monkeypatch.setattr(settings, "minio_bucket", "streamcut", raising=False)
    svc = StorageService()
    assert svc.enabled
    return svc


def test_upload_raises_storage_full(enabled_storage, monkeypatch):
    svc = enabled_storage
    fake_s3 = MagicMock()
    err = Exception("storage backend has reached its minimum free drive threshold")
    fake_s3.upload_file.side_effect = err
    monkeypatch.setattr(svc, "_get_s3", lambda: fake_s3)

    with pytest.raises(StorageFullError):
        svc.upload(Path("/tmp/x.mp4"), "processed/job/x.mp4")


def test_upload_reraises_other_errors(enabled_storage, monkeypatch):
    svc = enabled_storage
    fake_s3 = MagicMock()
    fake_s3.upload_file.side_effect = RuntimeError("network blip")
    monkeypatch.setattr(svc, "_get_s3", lambda: fake_s3)

    with pytest.raises(RuntimeError):
        svc.upload(Path("/tmp/x.mp4"), "processed/job/x.mp4")


def test_upload_bytes_raises_storage_full(enabled_storage, monkeypatch):
    svc = enabled_storage
    fake_s3 = MagicMock()
    err = Exception("boom")
    err.response = {"Error": {"Code": "InsufficientStorage"}}
    fake_s3.put_object.side_effect = err
    monkeypatch.setattr(svc, "_get_s3", lambda: fake_s3)

    with pytest.raises(StorageFullError):
        svc.upload_bytes(b"{}", "cache/x.json")
