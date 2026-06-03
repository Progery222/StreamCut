"""Tests for ffmpeg_video_codec_args helper (Item 6 NVENC support)."""

from __future__ import annotations

import utils.helpers
from config import settings
from utils.helpers import ffmpeg_video_codec_args


def test_libx264_default(monkeypatch):
    monkeypatch.setattr(settings, "use_gpu_encoder", False, raising=False)
    args = ffmpeg_video_codec_args(crf=23, preset="fast")
    assert args == ["-c:v", "libx264", "-preset", "fast", "-crf", "23"]


def test_libx264_custom_crf_preset(monkeypatch):
    monkeypatch.setattr(settings, "use_gpu_encoder", False, raising=False)
    args = ffmpeg_video_codec_args(crf=20, preset="medium")
    assert args == ["-c:v", "libx264", "-preset", "medium", "-crf", "20"]


def test_nvenc_when_enabled(monkeypatch):
    monkeypatch.setattr(settings, "use_gpu_encoder", True, raising=False)
    monkeypatch.setattr(settings, "gpu_encoder_preset", "p4", raising=False)
    monkeypatch.setattr(settings, "gpu_encoder_cq", 23, raising=False)
    monkeypatch.setattr(utils.helpers, "_nvenc_usable", lambda: True)
    args = ffmpeg_video_codec_args(crf=23, preset="fast")
    assert "h264_nvenc" in args
    assert "yuv420p" in args
    assert "-cq" in args
    # libx264 path absent
    assert "libx264" not in args
    assert "-crf" not in args


def test_nvenc_ignores_libx264_params(monkeypatch):
    """NVENC path must use settings.gpu_encoder_* — ignore caller's crf/preset."""
    monkeypatch.setattr(settings, "use_gpu_encoder", True, raising=False)
    monkeypatch.setattr(settings, "gpu_encoder_preset", "p7", raising=False)
    monkeypatch.setattr(settings, "gpu_encoder_cq", 19, raising=False)
    monkeypatch.setattr(utils.helpers, "_nvenc_usable", lambda: True)
    args = ffmpeg_video_codec_args(crf=99, preset="slow")  # caller hints ignored on NVENC
    assert "p7" in args
    assert "19" in args
    assert "99" not in args
    assert "slow" not in args


def test_nvenc_falls_back_to_libx264_when_unavailable(monkeypatch):
    """USE_GPU_ENCODER=true but NVENC not usable (e.g. lost GPU) -> libx264 instead of failing."""
    monkeypatch.setattr(settings, "use_gpu_encoder", True, raising=False)
    monkeypatch.setattr(utils.helpers, "_nvenc_usable", lambda: False)
    args = ffmpeg_video_codec_args(crf=23, preset="fast")
    assert args == ["-c:v", "libx264", "-preset", "fast", "-crf", "23"]
    assert "h264_nvenc" not in args


def test_nvenc_probe_cached(monkeypatch):
    """_nvenc_usable probes ffmpeg once, then serves cached result within the TTL window."""
    calls = {"n": 0}

    def fake_run(*a, **k):
        calls["n"] += 1

        class R:
            returncode = 0

        return R()

    monkeypatch.setattr(utils.helpers, "_nvenc_state", {"ok": None, "ts": 0.0})
    monkeypatch.setattr(utils.helpers.subprocess, "run", fake_run)
    assert utils.helpers._nvenc_usable() is True
    assert utils.helpers._nvenc_usable() is True
    assert calls["n"] == 1


def test_returns_list_of_strings(monkeypatch):
    """All elements must be strings — ffmpeg argv requires str (not int)."""
    monkeypatch.setattr(settings, "use_gpu_encoder", False, raising=False)
    args = ffmpeg_video_codec_args(crf=23)
    assert all(isinstance(a, str) for a in args)

    monkeypatch.setattr(settings, "use_gpu_encoder", True, raising=False)
    monkeypatch.setattr(utils.helpers, "_nvenc_usable", lambda: True)
    args = ffmpeg_video_codec_args(crf=23)
    assert all(isinstance(a, str) for a in args)
