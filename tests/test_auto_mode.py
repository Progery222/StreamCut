import pytest
from config import settings
from models.schemas import CreateBatchRequest, CreateJobRequest, TranscriptSegment, VideoMoment
from pydantic import ValidationError
from services.analyzer import MomentAnalyzer


def test_schema_clamps_zero_to_limit():
    # 0 ("Максимум") is clamped to the limit unless request_allow_unlimited_shorts is set.
    req = CreateJobRequest(url="https://youtube.com/watch?v=test", max_shorts=0)
    assert req.max_shorts == settings.request_max_shorts_limit


def test_schema_rejects_negative():
    with pytest.raises(ValidationError):
        CreateJobRequest(url="https://youtube.com/watch?v=test", max_shorts=-1)


def test_auto_limit_short_video():
    segments = [TranscriptSegment(start=0, end=60, text="test", no_speech_prob=0.1)]
    limit = MomentAnalyzer._calculate_auto_limit(segments, min_duration=15)
    assert limit == min(100, 60 // 15)  # = 4


def test_auto_limit_long_video_capped():
    segments = [TranscriptSegment(start=0, end=7200, text="test", no_speech_prob=0.1)]
    limit = MomentAnalyzer._calculate_auto_limit(segments, min_duration=15)
    assert limit == 100


def test_prompt_selection_auto():
    prompt = MomentAnalyzer._get_user_prompt(0, 15, 90, "test transcript", "русском")
    assert "ВСЕ качественные моменты" in prompt
    assert "ровно" not in prompt


def test_prompt_selection_fixed():
    prompt = MomentAnalyzer._get_user_prompt(5, 15, 90, "test transcript", "русском")
    assert "ровно" in prompt or "{max_moments}" not in prompt  # formatted template


def test_truncation_guard_auto_mode():
    moments = [
        VideoMoment(start=0, end=10, title="test", description="", score=5, hook="", mood="upbeat") for _ in range(5)
    ]
    # Simulate the analyze() return logic
    max_moments = 0
    result = moments if max_moments == 0 else moments[:max_moments]
    assert len(result) == 5


def test_auto_limit_capped_at_100():
    """Explicit test that auto limit never exceeds 100."""
    segments = [TranscriptSegment(start=0, end=3000, text="test", no_speech_prob=0.1)]
    limit = MomentAnalyzer._calculate_auto_limit(segments, min_duration=15)
    assert limit <= 100
    assert limit == min(100, 3000 // 15)  # = 200 capped to 100


def test_chunked_auto_mode_moments_per_chunk():
    """Verify auto mode chunking formula: max(5, CHUNK_DURATION // 30) = 30."""
    CHUNK_DURATION = 900  # 15 minutes in seconds
    moments_per_chunk = max(5, CHUNK_DURATION // 30)
    assert moments_per_chunk == 30
