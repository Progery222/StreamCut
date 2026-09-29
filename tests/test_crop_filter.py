"""SmartReframer.generate_crop_filter: the per-frame crop x expression must follow the keyframe
trajectory and stay parseable by ffmpeg for long clips (a flat sum of per-segment terms stopped
configuring past ~95 segments, i.e. any track clip longer than ~32 s fell back to a centre crop).
"""

import re
import shutil
import subprocess

import pytest
from services.reframer import CropKeyframe, SmartReframer

SRC_W, SRC_H = 1920, 1080
CROP_W = int(SRC_H * 9 / 16)
HALF = CROP_W // 2


def _keyframes(n: int) -> list[CropKeyframe]:
    # 3 fps samples wandering across (and past) both frame edges to exercise clamping.
    return [CropKeyframe(time=i / 3, x_center=200 + (i * 137) % 1600) for i in range(n)]


def _x_expr(crop_filter: str) -> str:
    match = re.fullmatch(rf"crop={CROP_W}:{SRC_H}:\((.*)\):0,scale=1080:1920", crop_filter)
    assert match, crop_filter
    return match.group(1)


def _x_of_t(expr: str):
    code = compile(expr.replace("\\,", ",").replace("if(", "_if(").replace("lt(", "_lt("), "<crop-x>", "eval")
    env = {"_if": lambda c, a, b: a if c else b, "_lt": lambda a, b: a < b}
    return lambda t: eval(code, {**env, "t": t})


def _reference_x(keyframes: list[CropKeyframe], t: float) -> float:
    ts = [round(kf.time, 3) for kf in keyframes]
    xs = [max(0, min(kf.x_center - HALF, SRC_W - CROP_W)) for kf in keyframes]
    if t >= ts[-1]:
        return xs[-1]
    i = max(k for k in range(len(ts) - 1) if t >= ts[k]) if t >= ts[0] else 0
    return xs[i] + (xs[i + 1] - xs[i]) * (t - ts[i]) / (ts[i + 1] - ts[i])


@pytest.mark.parametrize("n", [2, 7, 180, 600])
def test_crop_x_follows_keyframe_trajectory(n):
    keyframes = _keyframes(n)
    x_of_t = _x_of_t(_x_expr(SmartReframer().generate_crop_filter(keyframes, SRC_W, SRC_H)))
    last = keyframes[-1].time
    for step in range(int(last * 30) + 45):
        t = step / 30
        assert x_of_t(t) == pytest.approx(_reference_x(keyframes, t), abs=1e-6), t


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_ffmpeg_accepts_crop_filter_for_a_60s_clip():
    crop_filter = SmartReframer().generate_crop_filter(_keyframes(180), SRC_W, SRC_H)
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={SRC_W}x{SRC_H}:rate=30:duration=1",
            "-vf",
            crop_filter,
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr[-500:]
