import pytest
from models.schemas import (
    CreateBatchRequest,
    CreateJobRequest,
    CreateLocalBatchRequest,
    JobResponse,
    JobStatus,
    LocalVideoInfo,
    VideoMoment,
    WordTimestamp,
)
from pydantic import ValidationError


def test_create_job_request_defaults():
    req = CreateJobRequest(url="https://youtube.com/watch?v=test")
    assert req.language == "auto"
    assert req.max_shorts == 5
    assert req.caption_style == "default"
    assert req.reframe_mode == "center"


def test_create_job_request_requires_url():
    with pytest.raises(ValidationError):
        CreateJobRequest()


def test_create_job_request_rejects_empty_url():
    with pytest.raises(ValidationError):
        CreateJobRequest(url="   ")


def test_create_job_request_rejects_invalid_duration_window():
    with pytest.raises(ValidationError):
        CreateJobRequest(url="https://example.com/video", min_duration=90, max_duration=30)


def test_create_batch_request_trims_urls_and_removes_empty_values():
    req = CreateBatchRequest(urls=[" https://example.com/a ", "", "https://example.com/b"])
    assert req.urls == ["https://example.com/a", "https://example.com/b"]


def test_job_status_values():
    assert JobStatus.PENDING == "pending"
    assert JobStatus.DONE == "done"
    assert JobStatus.ERROR == "error"


def test_job_response_minimum_fields():
    resp = JobResponse(job_id="abc", status=JobStatus.PENDING, message="queued")
    assert resp.progress == 0
    assert resp.shorts is None


def test_video_moment_score_required():
    moment = VideoMoment(start=0.0, end=10.5, title="t", description="d", score=8)
    assert moment.end - moment.start == 10.5


def test_word_timestamp():
    w = WordTimestamp(word="hello", start=0.0, end=0.5)
    assert w.word == "hello"


def test_local_batch_defaults():
    req = CreateLocalBatchRequest(filenames=["stream.mp4"])
    assert req.max_shorts == 5
    assert req.footage_layout == "footage_bottom"
    assert req.add_watermark is True
    assert req.output_mode == "shorts"


def test_local_batch_rejects_empty_filenames():
    with pytest.raises(ValidationError):
        CreateLocalBatchRequest(filenames=[])


def test_local_batch_rejects_too_many_files():
    with pytest.raises(ValidationError):
        CreateLocalBatchRequest(filenames=[f"f{i}.mp4" for i in range(51)])


def test_local_batch_accepts_max_shorts_zero():
    req = CreateLocalBatchRequest(filenames=["a.mp4"], max_shorts=0)
    assert req.max_shorts == 0


def test_local_batch_rejects_negative_max_shorts():
    with pytest.raises(ValidationError):
        CreateLocalBatchRequest(filenames=["a.mp4"], max_shorts=-1)


def test_local_video_info_roundtrip():
    info = LocalVideoInfo(filename="a.mp4", size_bytes=1024, modified_at="2026-05-25T00:00:00+00:00")
    assert info.size_bytes == 1024
