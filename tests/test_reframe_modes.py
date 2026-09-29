"""Regression coverage for worker._reframe_clip: no reframe_mode may ever produce a
split-screen (the old "ai" path averaged face positions across a clip and put a centre
crop on top of a face crop, which on single-camera footage showed the same shot twice).
"""

import asyncio
import contextlib
from pathlib import Path

import pytest
import worker


class FakeCutter:
    def __init__(self, dims=(1920, 1080)):
        self.dims = dims
        self.calls = []

    async def _get_video_dimensions(self, clip_path):
        return self.dims

    async def convert_to_vertical(self, source, output_path):
        self.calls.append("center")

    async def convert_to_vertical_fit(self, source, output_path):
        self.calls.append("blur")

    async def convert_to_vertical_smart(self, source, output_path, crop_filter):
        self.calls.append("track")


class FakeReframer:
    """Class-level knobs so the fixture can configure behaviour before worker.SmartReframer()
    is called inside _reframe_clip (we don't control that instantiation directly)."""

    talking_head = False
    face_box = None
    fail_track = False
    calls: list[str] = []

    def is_talking_head(self, clip_path):
        FakeReframer.calls.append("is_talking_head")
        return FakeReframer.talking_head

    def detect_face_region(self, clip_path):
        FakeReframer.calls.append("detect_face_region")
        return FakeReframer.face_box

    async def compute_crop_trajectory(self, clip_path, src_w, src_h):
        FakeReframer.calls.append("compute_crop_trajectory")
        if FakeReframer.fail_track:
            raise RuntimeError("tracking blew up")
        return ["keyframe"]

    def generate_crop_filter(self, keyframes, src_w, src_h):
        return "crop=fake"


@contextlib.asynccontextmanager
async def _noop_gpu_slot(holder):
    yield


@pytest.fixture(autouse=True)
def _patch_worker(monkeypatch):
    monkeypatch.setattr(worker, "SmartReframer", FakeReframer)
    monkeypatch.setattr(worker, "gpu_slot", _noop_gpu_slot)
    FakeReframer.talking_head = False
    FakeReframer.face_box = None
    FakeReframer.fail_track = False
    FakeReframer.calls = []
    yield


def _run_reframe(cutter, reframe_mode):
    asyncio.run(worker._reframe_clip(cutter, reframe_mode, Path("clip.mp4"), Path("vertical.mp4"), "job1", 0))


def test_blur_mode_calls_fit():
    cutter = FakeCutter()
    _run_reframe(cutter, "blur")
    assert cutter.calls == ["blur"]
    assert FakeReframer.calls == []


def test_track_mode_calls_smart_and_no_face_detector():
    cutter = FakeCutter()
    _run_reframe(cutter, "track")
    assert cutter.calls == ["track"]
    assert "is_talking_head" not in FakeReframer.calls
    assert "detect_face_region" not in FakeReframer.calls


def test_ai_mode_small_face_now_blurs_not_splits():
    # Regression for the screen-1 bug: a small detected face used to route to split-screen.
    FakeReframer.talking_head = False
    FakeReframer.face_box = (1, 2, 3, 4)
    cutter = FakeCutter()
    _run_reframe(cutter, "ai")
    assert cutter.calls == ["blur"]


def test_ai_mode_talking_head_blurs():
    FakeReframer.talking_head = True
    cutter = FakeCutter()
    _run_reframe(cutter, "ai")
    assert cutter.calls == ["blur"]
    assert "detect_face_region" not in FakeReframer.calls


def test_ai_mode_no_faces_tracks():
    FakeReframer.talking_head = False
    FakeReframer.face_box = None
    cutter = FakeCutter()
    _run_reframe(cutter, "ai")
    assert cutter.calls == ["track"]


@pytest.mark.parametrize("mode", ["ai", "track", "blur"])
def test_portrait_source_is_center_padded_for_every_mode(mode):
    cutter = FakeCutter(dims=(1080, 1920))
    _run_reframe(cutter, mode)
    assert cutter.calls == ["center"]
    assert FakeReframer.calls == []


def test_track_failure_falls_back_to_center():
    FakeReframer.fail_track = True
    cutter = FakeCutter()
    _run_reframe(cutter, "track")
    assert cutter.calls == ["center"]


def test_square_source_goes_through_chosen_mode_not_center():
    # Only strictly portrait (h > w) sources take the plain-pad shortcut; a square 1:1
    # source must still go through the chosen mode, since convert_to_vertical only pads
    # when height > width and would otherwise centre-crop it instead.
    cutter = FakeCutter(dims=(1080, 1080))
    _run_reframe(cutter, "blur")
    assert cutter.calls == ["blur"]
