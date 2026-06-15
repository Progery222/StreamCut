"""Caption rendering must never emit overlapping subtitle events (which libass stacks on
screen). Regression test for the YouTube karaoke duplication: word-less segments (YouTube
auto-subs set words=[]) used to give every word the whole segment span, so a long segment
rendered all its word-highlight events at once — a wall of stacked, repeated text.
"""

from pathlib import Path

from models.schemas import TranscriptSegment
from services.caption_renderer import CaptionRenderer


def _ass_to_sec(t: str) -> float:
    h, m, rest = t.split(":")
    s, cs = rest.split(".")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(cs) / 100


def _dialogue_intervals(ass_path: Path) -> list[tuple[float, float]]:
    intervals = []
    for line in ass_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("Dialogue:"):
            # Dialogue: Layer,Start,End,Style,Name,ML,MR,MV,Effect,Text
            parts = line[len("Dialogue:") :].split(",", 9)
            intervals.append((_ass_to_sec(parts[1].strip()), _ass_to_sec(parts[2].strip())))
    return intervals


def _assert_strictly_sequential(intervals: list[tuple[float, float]]) -> None:
    assert intervals, "expected at least one Dialogue event"
    for start, end in intervals:
        assert end > start, f"non-positive-duration event {(start, end)}"
    ordered = sorted(intervals)
    for cur, nxt in zip(ordered, ordered[1:], strict=False):
        # At most one caption visible at any instant => no stacking.
        assert cur[1] <= nxt[0] + 1e-6, f"overlapping caption events: {cur} vs {nxt}"


def test_karaoke_wordless_segment_no_stacking(tmp_path):
    text = "look in more farmer group you in like the that they're all especially you see your watch list"
    seg = TranscriptSegment(start=0.0, end=8.0, text=text, words=[], no_speech_prob=0.0)
    out = tmp_path / "karaoke.ass"
    CaptionRenderer()._create_ass_karaoke([seg], out, video_start=0.0)
    _assert_strictly_sequential(_dialogue_intervals(out))


def test_karaoke_overlapping_wordless_segments_no_stacking(tmp_path):
    # Two YouTube-style segments whose time ranges overlap (3.0–4.0) must not stack.
    a = TranscriptSegment(start=0.0, end=4.0, text="hello world this is", words=[], no_speech_prob=0.0)
    b = TranscriptSegment(start=3.0, end=7.0, text="this is a test now", words=[], no_speech_prob=0.0)
    out = tmp_path / "karaoke_overlap.ass"
    CaptionRenderer()._create_ass_karaoke([a, b], out, video_start=0.0)
    _assert_strictly_sequential(_dialogue_intervals(out))


def test_default_style_overlapping_segments_no_stacking(tmp_path):
    a = TranscriptSegment(start=0.0, end=4.0, text="hello world this is", words=[], no_speech_prob=0.0)
    b = TranscriptSegment(start=3.0, end=7.0, text="this is a test now", words=[], no_speech_prob=0.0)
    out = tmp_path / "default.ass"
    CaptionRenderer()._create_ass_subtitles([a, b], out, style="default", video_start=0.0)
    _assert_strictly_sequential(_dialogue_intervals(out))
