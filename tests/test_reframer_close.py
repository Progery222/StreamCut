"""SmartReframer.close() releases the MediaPipe FaceDetection graph. Left open, each
instance leaks ~15 MiB and 7 OS threads; every method that can create the detector must
close it, on the same thread, before returning.
"""

from pathlib import Path

import services.reframer as reframer_module
from services.reframer import SmartReframer


class FakeCapture:
    """Always reports empty/zero video data, so every caller hits its own
    no-frames-found short-circuit without needing real video I/O."""

    def __init__(self, *_args, **_kwargs):
        pass

    def get(self, _prop):
        return 0.0

    def set(self, _prop, _value):
        return True

    def read(self):
        return False, None

    def release(self):
        pass


def _spy_close(monkeypatch):
    calls = []
    monkeypatch.setattr(SmartReframer, "close", lambda self: calls.append("close"))
    return calls


def test_is_talking_head_closes_detector(monkeypatch):
    monkeypatch.setattr(reframer_module.cv2, "VideoCapture", FakeCapture)
    calls = _spy_close(monkeypatch)

    SmartReframer().is_talking_head(Path("clip.mp4"))

    assert calls == ["close"]


def test_detect_face_region_closes_detector(monkeypatch):
    monkeypatch.setattr(reframer_module.cv2, "VideoCapture", FakeCapture)
    calls = _spy_close(monkeypatch)

    SmartReframer().detect_face_region(Path("clip.mp4"))

    assert calls == ["close"]


def test_compute_sync_closes_detector(monkeypatch):
    monkeypatch.setattr(reframer_module.cv2, "VideoCapture", FakeCapture)
    calls = _spy_close(monkeypatch)

    SmartReframer()._compute_sync(Path("clip.mp4"), 1920, 1080)

    assert calls == ["close"]


def test_close_closes_detector_once_and_resets():
    r = SmartReframer()
    closed = []

    class FakeDetector:
        def close(self):
            closed.append("closed")

    r._face_detector = FakeDetector()

    r.close()

    assert closed == ["closed"]
    assert r._face_detector is None
