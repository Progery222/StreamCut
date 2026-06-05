from enum import Enum
from typing import Literal

from config import settings
from pydantic import BaseModel, Field, field_validator, model_validator

FootageLayout = Literal["none", "background", "footage_top", "footage_bottom"]
CaptionPosition = Literal["auto", "fixed_bottom"]
OutputMode = Literal["shorts", "posts", "both"]


class JobStatus(str, Enum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    TRANSCRIBING = "transcribing"
    ANALYZING = "analyzing"
    CUTTING = "cutting"
    RENDERING = "rendering"
    PUBLISHING = "publishing"
    DONE = "done"
    ERROR = "error"


def _clamp_max_shorts(v: int | None) -> int | None:
    """Server-side volume clamp for max_shorts (request models).

    None -> default; 0 -> unlimited only if explicitly allowed, else the limit;
    else min(v, limit). Keeps a single >limit value from 422ing before the clamp runs.
    """
    if v is None:
        return settings.request_default_max_shorts
    if v == 0:
        return 0 if settings.request_allow_unlimited_shorts else settings.request_max_shorts_limit
    return min(v, settings.request_max_shorts_limit)


class CreateJobRequest(BaseModel):
    url: str = Field(min_length=1, max_length=settings.request_max_url_length)
    language: str | None = "auto"
    max_shorts: int | None = Field(default=settings.request_default_max_shorts, ge=0)
    min_duration: int | None = Field(
        default=settings.min_short_duration, ge=1, le=settings.request_max_duration_seconds
    )
    max_duration: int | None = Field(
        default=settings.max_short_duration, ge=1, le=settings.request_max_duration_seconds
    )
    caption_style: str | None = "default"
    reframe_mode: str | None = "center"
    add_music: str | None = "none"  # none, upbeat, calm, motivation
    footage_layout: FootageLayout = "none"
    footage_category: str | None = None  # filter footage library by category
    caption_position: CaptionPosition = "auto"  # auto → follows layout; fixed_bottom → always y≈1420
    add_watermark: bool = True  # add rumble.com watermark to video
    srt_timecodes: list[dict] | None = None  # [{start, end, title?}]
    publish_targets: list[str] | None = None
    output_mode: OutputMode = "shorts"
    post_footer: str | None = None

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("url must not be empty")
        return v

    @field_validator("max_shorts")
    @classmethod
    def clamp_max_shorts(cls, v: int | None) -> int | None:
        return _clamp_max_shorts(v)

    @model_validator(mode="after")
    def validate_duration_window(self) -> "CreateJobRequest":
        if self.min_duration is not None and self.max_duration is not None and self.min_duration > self.max_duration:
            raise ValueError("min_duration must be <= max_duration")
        return self


class CreateBatchRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=settings.request_max_batch_urls)
    language: str | None = "auto"
    max_shorts: int | None = Field(default=settings.request_default_max_shorts, ge=0)
    min_duration: int | None = Field(
        default=settings.min_short_duration, ge=1, le=settings.request_max_duration_seconds
    )
    max_duration: int | None = Field(
        default=settings.max_short_duration, ge=1, le=settings.request_max_duration_seconds
    )
    caption_style: str | None = "default"
    reframe_mode: str | None = "center"
    add_music: str | None = "none"
    footage_layout: FootageLayout = "none"
    footage_category: str | None = None
    caption_position: CaptionPosition = "auto"
    add_watermark: bool = True
    publish_targets: list[str] | None = None
    output_mode: OutputMode = "shorts"
    post_footer: str | None = None

    @field_validator("urls")
    @classmethod
    def validate_urls(cls, v: list[str]) -> list[str]:
        urls = [url.strip() for url in v if url and url.strip()]
        if not urls:
            raise ValueError("urls must contain at least one non-empty URL")
        if any(len(url) > settings.request_max_url_length for url in urls):
            raise ValueError(f"each URL must be at most {settings.request_max_url_length} characters")
        return urls

    @field_validator("max_shorts")
    @classmethod
    def clamp_max_shorts(cls, v: int | None) -> int | None:
        return _clamp_max_shorts(v)

    @model_validator(mode="after")
    def validate_duration_window(self) -> "CreateBatchRequest":
        if self.min_duration is not None and self.max_duration is not None and self.min_duration > self.max_duration:
            raise ValueError("min_duration must be <= max_duration")
        return self


class BatchResponse(BaseModel):
    batch_id: str
    jobs: list["JobResponse"]
    total: int


class StopResponse(BaseModel):
    stopped: list[str]
    already_terminal: list[str]
    total: int


class LocalVideoInfo(BaseModel):
    filename: str
    size_bytes: int
    modified_at: str


class CreateLocalBatchRequest(BaseModel):
    filenames: list[str]
    source_dir: str | None = None
    output_dir: str | None = None
    language: str | None = "auto"
    max_shorts: int | None = 5
    min_duration: int | None = 15
    max_duration: int | None = 60
    caption_style: str | None = "default"
    reframe_mode: str | None = "center"
    add_music: str | None = "none"
    footage_layout: FootageLayout = "footage_bottom"
    footage_category: str | None = None
    caption_position: CaptionPosition = "auto"
    add_watermark: bool = True
    output_mode: OutputMode = "shorts"
    post_footer: str | None = None

    @field_validator("max_shorts")
    @classmethod
    def clamp_max_shorts(cls, v: int | None) -> int | None:
        return _clamp_max_shorts(v)

    @field_validator("filenames")
    @classmethod
    def validate_filenames(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("filenames must not be empty")
        if len(v) > 50:
            raise ValueError("max 50 files per batch")
        return v


class StepInfo(BaseModel):
    id: str
    label: str
    status: str = "pending"  # pending, active, done, error
    detail: str | None = None


class PostItem(BaseModel):
    type: Literal["meaningful", "trigger", "bite"]
    content: str
    hook: str | None = None
    body: str | None = None
    char_count: int
    platform: str
    moment_title: str | None = None


class JobResponse(BaseModel):
    job_id: str
    status: JobStatus
    message: str
    progress: int = 0
    steps: list[dict] | None = None
    shorts: list[dict] | None = None
    posts: list[PostItem] | None = None
    error: str | None = None
    video_title: str | None = None
    post_collection_id: str | None = None


class VideoMoment(BaseModel):
    start: float
    end: float
    title: str
    description: str
    score: int
    hook: str | None = None
    mood: str | None = None


class WordTimestamp(BaseModel):
    word: str
    start: float
    end: float


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str
    words: list[WordTimestamp] | None = None
    no_speech_prob: float | None = None


class SavedPostCollection(BaseModel):
    id: str
    username: str
    video_title: str
    posts: list[PostItem]
    created_at: str
    job_id: str | None = None


class PostCollectionSummary(BaseModel):
    id: str
    video_title: str
    created_at: str
    post_count: int
    platforms: list[str]


class PostSearchQuery(BaseModel):
    search: str | None = None
    platform: str | None = None
    limit: int = Field(default=settings.posts_default_limit, ge=1, le=settings.posts_max_limit)
    offset: int = Field(default=0, ge=0)
