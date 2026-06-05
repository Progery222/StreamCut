"""Tests for StorageService TLS verify + hard-fail bucket check (US-001 Lane 0)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from config import settings
from services.storage import StorageService


@pytest.fixture(autouse=True)
def _reset_storage_minio_env(monkeypatch):
    monkeypatch.setattr(settings, "minio_url", "https://minio.test:9000", raising=False)
    monkeypatch.setattr(settings, "minio_access_key", "AK", raising=False)
    monkeypatch.setattr(settings, "minio_secret_key", "SK", raising=False)
    monkeypatch.setattr(settings, "minio_bucket", "streamcut", raising=False)
    monkeypatch.setattr(settings, "minio_public_url", "", raising=False)
    monkeypatch.setattr(settings, "minio_tls_verify", True, raising=False)
    monkeypatch.setattr(settings, "minio_ca_bundle", "", raising=False)
    monkeypatch.setattr(settings, "minio_skip_bucket_check", False, raising=False)


def test_verify_defaults_to_true(monkeypatch):
    svc = StorageService()
    assert svc._resolve_verify() is True


def test_verify_false_when_flag_off(monkeypatch):
    monkeypatch.setattr(settings, "minio_tls_verify", False, raising=False)
    svc = StorageService()
    # Critical: must be the literal False, not "" or True (Critic ITERATE finding)
    assert svc._resolve_verify() is False


def test_ca_bundle_overrides_verify_flag(monkeypatch):
    monkeypatch.setattr(settings, "minio_ca_bundle", "/etc/ssl/certs/internal-ca.pem", raising=False)
    monkeypatch.setattr(settings, "minio_tls_verify", False, raising=False)
    svc = StorageService()
    assert svc._resolve_verify() == "/etc/ssl/certs/internal-ca.pem"


def test_boto3_client_receives_verify_false(monkeypatch):
    monkeypatch.setattr(settings, "minio_tls_verify", False, raising=False)

    fake_client = MagicMock()
    fake_client.head_bucket.return_value = {"ResponseMetadata": {"HTTPStatusCode": 200}}
    fake_boto3 = MagicMock()
    fake_boto3.client.return_value = fake_client

    with patch.dict("sys.modules", {"boto3": fake_boto3, "botocore.config": MagicMock()}):
        svc = StorageService()
        svc._get_s3()

    call_kwargs = fake_boto3.client.call_args.kwargs
    assert call_kwargs["verify"] is False


def test_boto3_client_receives_verify_true_by_default(monkeypatch):
    fake_client = MagicMock()
    fake_client.head_bucket.return_value = {"ResponseMetadata": {"HTTPStatusCode": 200}}
    fake_boto3 = MagicMock()
    fake_boto3.client.return_value = fake_client

    with patch.dict("sys.modules", {"boto3": fake_boto3, "botocore.config": MagicMock()}):
        svc = StorageService()
        svc._get_s3()

    call_kwargs = fake_boto3.client.call_args.kwargs
    assert call_kwargs["verify"] is True


def test_bucket_check_hard_fails_on_403(monkeypatch):
    fake_client = MagicMock()
    fake_client.head_bucket.side_effect = Exception("403 Forbidden")
    fake_client.create_bucket.side_effect = Exception("403 also on create")
    fake_boto3 = MagicMock()
    fake_boto3.client.return_value = fake_client

    with patch.dict("sys.modules", {"boto3": fake_boto3, "botocore.config": MagicMock()}):
        svc = StorageService()
        with pytest.raises(RuntimeError, match="inaccessible"):
            svc._get_s3()


def test_skip_bucket_check_escape_hatch(monkeypatch):
    monkeypatch.setattr(settings, "minio_skip_bucket_check", True, raising=False)
    fake_client = MagicMock()
    fake_client.head_bucket.side_effect = Exception("would fail")
    fake_boto3 = MagicMock()
    fake_boto3.client.return_value = fake_client

    with patch.dict("sys.modules", {"boto3": fake_boto3, "botocore.config": MagicMock()}):
        svc = StorageService()
        # Must NOT raise — escape hatch active
        svc._get_s3()

    # head_bucket may not be called at all because of skip flag
    assert fake_client.head_bucket.call_count == 0
