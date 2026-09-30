"""Moment selection: the 0.7 flat speech-density cutoff dropped ordinary two-person dialogue
(prod logs: 5->1, 16->4, 13->8, 37->28 kept, mostly 60-69% density with no real dead air).
Replaced by a silence-gap rule; validated moments below the requested count now get topped
up with extra provider round(s) instead of silently returning fewer shorts than asked for.
"""

import asyncio
import json

import pytest
from config import settings
from models.schemas import TranscriptSegment, VideoMoment, WordTimestamp
from services.analyzer import MomentAnalyzer


@pytest.fixture
def analyzer(monkeypatch):
    monkeypatch.setattr(settings, "analyzer_provider", "openai", raising=False)
    return MomentAnalyzer()


# ── Gap/density validation ──────────────────────────────────────────────────


def test_dialogue_moment_kept_despite_low_density_when_no_long_gap(analyzer):
    # 3 segments of 4s speech separated by 2.9s gaps (_speech_density works on segment
    # boundaries): density = 12/17.8 = 67%, which the old flat 0.7 cutoff would have
    # dropped — normal back-and-forth dialogue, exactly the prod-log regression. The
    # longest pause is 2.9s, under the new 3.0s gap ceiling, so it must be kept.
    segments = [
        TranscriptSegment(start=0.0, end=4.0, text="hello there how are you", no_speech_prob=0.0),
        TranscriptSegment(start=6.9, end=10.9, text="doing today my friend", no_speech_prob=0.0),
        TranscriptSegment(start=13.8, end=17.8, text="great to see you here", no_speech_prob=0.0),
    ]

    m = {"start": 0, "end": 17.8, "title": "dialogue", "description": "d", "score": 7}
    result = analyzer._validate_moment(
        m, segments, segments, total_duration=17.8, min_duration=5, max_duration=60, fallback_index=1
    )

    assert result is not None
    assert result.title == "dialogue"


def test_moment_with_long_silence_gap_is_dropped(analyzer):
    # Density is high (16/21 = 76%, easily above both the old 0.7 cutoff and the new 0.45
    # floor) but there's a 5s silent gap between the two segments — must be dropped for that
    # alone.
    segments = [
        TranscriptSegment(start=0, end=8, text="hello there how are you doing today", no_speech_prob=0.0),
        TranscriptSegment(start=13, end=21, text="great to see you my friend indeed", no_speech_prob=0.0),
    ]

    m = {"start": 0, "end": 21, "title": "gappy", "description": "d", "score": 7}
    result = analyzer._validate_moment(
        m, segments, segments, total_duration=21, min_duration=5, max_duration=60, fallback_index=1
    )

    assert result is None


def test_max_silence_gap_uses_word_timestamps_when_present(analyzer):
    words = [WordTimestamp(word="a", start=0.0, end=1.0), WordTimestamp(word="b", start=8.0, end=9.0)]
    segment = TranscriptSegment(start=0.0, end=9.0, text="a b", words=words, no_speech_prob=0.0)

    gap = analyzer._max_silence_gap([segment], 0.0, 9.0)

    assert gap == pytest.approx(7.0)  # the inter-word gap, not the segment's own [0,9] span


# ── Dedup ────────────────────────────────────────────────────────────────────


def test_overlapping_duplicates_removed_keeps_higher_score(analyzer):
    low_score = VideoMoment(start=0, end=20, title="low", description="", score=5, hook=None, mood="upbeat")
    high_score = VideoMoment(start=5, end=30, title="high", description="", score=9, hook=None, mood="upbeat")
    distinct = VideoMoment(start=100, end=120, title="distinct", description="", score=6, hook=None, mood="upbeat")

    kept = analyzer._dedupe([low_score, high_score, distinct])

    titles = {m.title for m in kept}
    assert titles == {"high", "distinct"}


def test_non_overlapping_or_minor_overlap_both_kept(analyzer):
    a = VideoMoment(start=0, end=20, title="a", description="", score=8, hook=None, mood="upbeat")
    # Overlap = [18,20] = 2s; shorter duration = 20s; ratio = 0.1, well under the 0.5 cutoff.
    b = VideoMoment(start=18, end=38, title="b", description="", score=7, hook=None, mood="upbeat")

    kept = analyzer._dedupe([a, b])

    assert {m.title for m in kept} == {"a", "b"}


# ── Auto target formula ─────────────────────────────────────────────────────


def test_auto_target_formula():
    segments = [TranscriptSegment(start=0, end=1000, text="x", no_speech_prob=0.0)]
    # speech_seconds=1000, avg_dur=(20+40)/2=30 -> round(1000/(1.5*30)) = round(22.2) = 22
    target = MomentAnalyzer._compute_auto_target(segments, min_duration=20, max_duration=40)
    assert target == 22


def test_auto_target_formula_clamped_to_minimum():
    segments = [TranscriptSegment(start=0, end=10, text="x", no_speech_prob=0.0)]
    target = MomentAnalyzer._compute_auto_target(segments, min_duration=20, max_duration=40)
    assert target == 3


def test_auto_target_formula_clamped_to_maximum():
    segments = [TranscriptSegment(start=0, end=100_000, text="x", no_speech_prob=0.0)]
    target = MomentAnalyzer._compute_auto_target(segments, min_duration=20, max_duration=40)
    assert target == 100


# ── Top-up ───────────────────────────────────────────────────────────────────


def test_top_up_requests_more_and_stops_at_target(analyzer, monkeypatch):
    segments = [TranscriptSegment(start=0, end=200, text="word " * 100, no_speech_prob=0.0)]

    async def fake_analyze_chunked(*_a, **_k):
        return json.dumps({"moments": [{"start": 0, "end": 20, "title": "first", "description": "", "score": 9}]})

    call_log: list[str] = []

    async def fake_call_provider(prompt):
        call_log.append(prompt)
        return json.dumps(
            {
                "moments": [
                    {"start": 40, "end": 60, "title": "second", "description": "", "score": 8},
                    {"start": 80, "end": 100, "title": "third", "description": "", "score": 7},
                ]
            }
        )

    monkeypatch.setattr(analyzer, "_analyze_chunked", fake_analyze_chunked)
    monkeypatch.setattr(analyzer, "_call_provider", fake_call_provider)

    moments = asyncio.run(analyzer.analyze(segments=segments, max_moments=3, min_duration=10, max_duration=60))

    assert len(moments) == 3
    assert {m.title for m in moments} == {"first", "second", "third"}
    # Target (3) was reached by the first top-up call — must not keep asking for more.
    assert len(call_log) == 1


def test_top_up_prompt_lists_existing_ranges(analyzer, monkeypatch):
    segments = [TranscriptSegment(start=0, end=200, text="word " * 100, no_speech_prob=0.0)]

    async def fake_analyze_chunked(*_a, **_k):
        return json.dumps({"moments": [{"start": 10, "end": 30, "title": "first", "description": "", "score": 9}]})

    captured_prompts: list[str] = []

    async def fake_call_provider(prompt):
        captured_prompts.append(prompt)
        return json.dumps({"moments": []})

    monkeypatch.setattr(analyzer, "_analyze_chunked", fake_analyze_chunked)
    monkeypatch.setattr(analyzer, "_call_provider", fake_call_provider)

    asyncio.run(analyzer.analyze(segments=segments, max_moments=5, min_duration=10, max_duration=60))

    assert len(captured_prompts) == 1
    assert "[10-30]" in captured_prompts[0]


def test_top_up_not_triggered_when_target_already_met(analyzer, monkeypatch):
    segments = [TranscriptSegment(start=0, end=200, text="word " * 100, no_speech_prob=0.0)]

    async def fake_analyze_chunked(*_a, **_k):
        return json.dumps(
            {
                "moments": [
                    {"start": 0, "end": 20, "title": "first", "description": "", "score": 9},
                    {"start": 40, "end": 60, "title": "second", "description": "", "score": 8},
                ]
            }
        )

    call_log: list[str] = []

    async def fake_call_provider(prompt):
        call_log.append(prompt)
        return json.dumps({"moments": []})

    monkeypatch.setattr(analyzer, "_analyze_chunked", fake_analyze_chunked)
    monkeypatch.setattr(analyzer, "_call_provider", fake_call_provider)

    moments = asyncio.run(analyzer.analyze(segments=segments, max_moments=2, min_duration=10, max_duration=60))

    assert len(moments) == 2
    assert call_log == []


def test_auto_mode_target_counts_short_replies_filtered_from_the_prompt(analyzer, monkeypatch):
    # 40 × (6 s statement + 2 s "Ну да" reply): the prompt filter drops the short replies, but the
    # "Максимум" target must still be computed from all speech (320 s -> round(320/(1.5*30)) = 7).
    segments = []
    for k in range(40):
        t = k * 8.0
        statement = " ".join(f"w{k}_{i}" for i in range(20))  # unique, so repetition filter keeps it
        segments.append(TranscriptSegment(start=t, end=t + 6, text=statement, no_speech_prob=0.0))
        segments.append(TranscriptSegment(start=t + 6, end=t + 8, text=f"Ну да {k}", no_speech_prob=0.0))

    seen = {}

    async def fake_analyze_chunked(*_a, auto_target=None, **_k):
        seen["auto_target"] = auto_target
        return json.dumps({"moments": []})

    async def fake_call_provider(prompt):
        return json.dumps({"moments": []})

    monkeypatch.setattr(analyzer, "_analyze_chunked", fake_analyze_chunked)
    monkeypatch.setattr(analyzer, "_call_provider", fake_call_provider)

    asyncio.run(analyzer.analyze(segments=segments, max_moments=0, min_duration=20, max_duration=40))

    assert seen["auto_target"] == 7
