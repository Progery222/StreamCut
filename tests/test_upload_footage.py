"""Tests for upload_footage_to_minio.py (US-003 Lane 2)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from scripts.upload_footage_to_minio import upload_footage


@pytest.fixture
def footage_tree(tmp_path: Path) -> Path:
    """Build a tiny synthetic footage_library/ for upload tests."""
    root = tmp_path / "footage_library"
    root.mkdir()

    (root / "library.json").write_text(json.dumps({"version": 2, "categories": {}}))

    (root / "gta").mkdir()
    (root / "gta" / "a_chunk_0001_d15s.mp4").write_bytes(b"video1")
    (root / "gta" / "a_chunk_0002_d20s.mp4").write_bytes(b"video2")

    (root / "paint").mkdir()
    (root / "paint" / "b_chunk_0001_d15s.mp4").write_bytes(b"video3")

    # Non-video files should be ignored.
    (root / "gta" / "readme.txt").write_text("ignored")
    return root


def test_upload_manifest_first_then_chunks(footage_tree: Path):
    fake_storage = MagicMock()
    fake_storage.enabled = True
    fake_storage.exists.return_value = False  # nothing uploaded yet
    fake_storage.list_keys.return_value = []

    with patch("scripts.upload_footage_to_minio.storage", fake_storage):
        uploaded, skipped, failed = upload_footage(footage_tree)

    assert uploaded == 3
    assert skipped == 0
    assert failed == 0

    upload_keys = [call.args[1] for call in fake_storage.upload.call_args_list]
    # Manifest MUST be first
    assert upload_keys[0] == "footage_library/library.json"
    # All chunks present with correct s3_key prefix
    assert "footage_library/gta/a_chunk_0001_d15s.mp4" in upload_keys
    assert "footage_library/gta/a_chunk_0002_d20s.mp4" in upload_keys
    assert "footage_library/paint/b_chunk_0001_d15s.mp4" in upload_keys


def test_skip_already_present(footage_tree: Path):
    fake_storage = MagicMock()
    fake_storage.enabled = True
    # Pre-flight list_keys returns existing keys — used as the skip-set (O(1) lookup).
    fake_storage.list_keys.return_value = ["footage_library/gta/a_chunk_0001_d15s.mp4"]

    with patch("scripts.upload_footage_to_minio.storage", fake_storage):
        uploaded, skipped, failed = upload_footage(footage_tree)

    assert uploaded == 2
    assert skipped == 1
    assert failed == 0
    # Per-chunk storage.exists() must NOT be called — skip uses the pre-fetched set.
    assert fake_storage.exists.call_count == 0


def test_failed_upload_counted(footage_tree: Path):
    fake_storage = MagicMock()
    fake_storage.enabled = True
    fake_storage.exists.return_value = False
    fake_storage.list_keys.return_value = []

    # First chunk uploads fail, others succeed. (Manifest upload is the first call.)
    call_count = {"n": 0}

    def upload_side(*args, **kwargs):
        call_count["n"] += 1
        if call_count["n"] == 2:  # First chunk after manifest
            raise OSError("simulated network error")
        return "url"

    fake_storage.upload.side_effect = upload_side

    with patch("scripts.upload_footage_to_minio.storage", fake_storage):
        uploaded, skipped, failed = upload_footage(footage_tree)

    assert failed == 1
    assert uploaded == 2  # 2 of 3 chunks succeed


def test_non_video_files_ignored(footage_tree: Path):
    fake_storage = MagicMock()
    fake_storage.enabled = True
    fake_storage.exists.return_value = False
    fake_storage.list_keys.return_value = []

    with patch("scripts.upload_footage_to_minio.storage", fake_storage):
        uploaded, _, _ = upload_footage(footage_tree)

    # 1 manifest + 3 mp4 chunks = 4 total uploads (readme.txt ignored)
    assert fake_storage.upload.call_count == 4
    upload_keys = [call.args[1] for call in fake_storage.upload.call_args_list]
    assert not any(k.endswith("readme.txt") for k in upload_keys)


def test_missing_manifest_raises(tmp_path: Path):
    empty = tmp_path / "no_manifest"
    empty.mkdir()
    (empty / "gta").mkdir()
    (empty / "gta" / "x.mp4").write_bytes(b"")

    fake_storage = MagicMock()
    fake_storage.enabled = True

    with patch("scripts.upload_footage_to_minio.storage", fake_storage):
        with pytest.raises(FileNotFoundError, match="Manifest"):
            upload_footage(empty)


def test_storage_disabled_raises(footage_tree: Path):
    fake_storage = MagicMock()
    fake_storage.enabled = False

    with patch("scripts.upload_footage_to_minio.storage", fake_storage):
        with pytest.raises(RuntimeError, match="StorageService not enabled"):
            upload_footage(footage_tree)


def test_preflight_list_keys_called(footage_tree: Path):
    """Pre-flight check via list_keys triggers _ensure_bucket inside storage,
    and its result is reused as the skip-set (no per-chunk HEAD requests)."""
    fake_storage = MagicMock()
    fake_storage.enabled = True
    fake_storage.list_keys.return_value = []

    with patch("scripts.upload_footage_to_minio.storage", fake_storage):
        upload_footage(footage_tree)

    fake_storage.list_keys.assert_called_with("footage_library/")
    # Per-chunk exists() must be replaced by set lookup
    assert fake_storage.exists.call_count == 0
