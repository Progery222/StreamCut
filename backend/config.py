from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_env: str = "local"
    log_level: str = "INFO"
    cors_origins: str = "*"
    openai_api_key: str
    # Forward proxy for OpenAI traffic ONLY (e.g. http://146.103.120.54:3128). Needed when the
    # server egress is geo-blocked by OpenAI and the CF AI Gateway lands on a blocked colo (MSQ).
    # Scoped on purpose: a global HTTPS_PROXY would also route yt-dlp video downloads.
    openai_proxy: str = ""
    redis_url: str = "redis://localhost:6379/0"
    storage_path: str = "/app/storage"
    music_path: str = "/app/music"
    fonts_path: str = "/app/fonts"
    watermark_logo_path: str = "/app/storage/rumble_logo.png"
    watermark_text: str = "rumble.com/PhilGodlewski"
    max_video_duration: int = 3600
    whisper_model: str = "medium"  # local: tiny|base|small|medium|large-v3|distil-large-v3
    transcription_language: str = "auto"
    transcription_lock_ttl_seconds: int = 600
    transcription_chunk_duration_seconds: int = 600
    transcription_concurrency: int = 3
    # Local faster-whisper (GPU). device="auto" -> CUDA if available, else CPU.
    whisper_device: str = "auto"  # auto|cuda|cpu
    whisper_compute_type: str = "int8_float16"  # int8_float16|float16|int8 (cpu)
    whisper_beam_size: int = 5
    whisper_vad_filter: bool = True
    gpu_transcription_concurrency: int = 1  # concurrent GPU inferences per worker process
    # Cross-process GPU gate (Redis counting-semaphore). Caps TOTAL concurrent GPU work
    # (whisper inference + YOLO reframer + NVENC encode) across ALL Celery prefork processes,
    # which an in-process asyncio.Semaphore cannot do. See services/gpu_gate.py.
    gpu_concurrency: int = 2  # total concurrent GPU operations across all worker processes
    gpu_slot_ttl_seconds: int = 1800  # TTL backstop: auto-frees a slot if a holder dies mid-op
    transcription_fallback_provider: str = "groq"  # used when local model unavailable (groq, never paid openai)
    # Never auto-fall back to the PAID OpenAI Whisper API for audio. Keep False so the chain is
    # local faster-whisper -> Groq -> fail, instead of silently spending on OpenAI when Groq is down.
    transcription_allow_openai_fallback: bool = False
    # Max local-folder batch jobs processed in parallel (0 = no limit, bounded by CELERY_CONCURRENCY)
    local_batch_concurrency: int = 2
    max_shorts: int = 7
    min_short_duration: int = 15
    max_short_duration: int = 60
    render_clip_concurrency: int = 3  # concurrent clips rendered per job (ffmpeg fan-out)
    request_default_max_shorts: int = 5
    request_max_shorts_limit: int = 50
    request_allow_unlimited_shorts: bool = True
    request_max_batch_urls: int = 50
    request_max_url_length: int = 4096
    request_max_duration_seconds: int = 3600
    # Admission control / backpressure for the shared GPU box. These cap QUEUE DEPTH, not
    # concurrency — real parallelism is bounded by CELERY_CONCURRENCY + the GPU gate, so queued
    # jobs just wait. Sized to fit a full batch (schema max 50 items) so a batch is never rejected
    # by its own size. Lower them in .env for stricter multi-user fairness.
    request_max_active_jobs: int = 60  # global cap on non-terminal jobs; excess submissions get HTTP 429
    request_max_active_jobs_per_user: int = 50
    # Per-IP rate limits (requests/minute). Protect bcrypt (/auth/*) and yt-dlp (/video-info) from abuse.
    rate_limit_auth_per_minute: int = 10
    rate_limit_video_info_per_minute: int = 20
    auth_username_max_length: int = 64
    auth_password_max_length: int = 128
    # Celery safety nets (a hung ffmpeg/yt-dlp must not wedge a 2-slot pool forever).
    celery_task_time_limit_seconds: int = 5400  # hard kill
    celery_task_soft_time_limit_seconds: int = 5100  # soft: pipeline try/except marks job error first
    celery_max_tasks_per_child: int = 40  # bound CUDA/Python memory growth across tasks
    ffmpeg_subprocess_timeout_seconds: int = 1800  # per ffmpeg/ffprobe proc.communicate()
    posts_default_limit: int = 20
    posts_max_limit: int = 100
    jwt_secret: str = "change-me-in-production"
    jwt_expire_minutes: int = 1440
    job_state_ttl_seconds: int = 86400
    batch_ttl_seconds: int = 86400
    preset_ttl_seconds: int = 7776000
    celery_result_expires_seconds: int = 86400
    footage_session_ttl_seconds: int = 86400
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    oauth_encryption_key: str = ""
    app_base_url: str = "http://localhost"
    cleanup_interval_hours: int = 1
    file_max_age_hours: int = 24
    delete_source_after_processing: bool = True
    groq_api_key: str = ""
    gemini_api_key: str = ""
    transcription_provider: str = "openai"  # local | faster_whisper | openai | groq
    analyzer_provider: str = "openai"  # openai, gemini or ollama
    analyzer_api_concurrency: int = 4  # max concurrent LLM calls per job (post_generator fan-out)
    analyzer_openai_model: str = "gpt-4o-mini"
    # OpenAI-compatible chat endpoint for the analyzer/post generator (e.g. OpenRouter).
    # Empty = OpenAI via OPENAI_API_KEY/OPENAI_BASE_URL, same as before. Whisper clients never use these.
    llm_base_url: str = ""
    llm_api_key: str = ""
    analyzer_gemini_model: str = "gemini-2.0-flash"
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "gemma4"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_whisper_model: str = "whisper-large-v3"
    openai_whisper_model: str = "whisper-1"
    r2_endpoint: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    r2_public_url: str = ""
    # MinIO / S3-compatible storage (preferred over R2)
    minio_url: str = ""
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "streamcut"
    minio_public_url: str = ""
    minio_tls_verify: bool = True
    minio_ca_bundle: str = ""
    minio_skip_bucket_check: bool = False
    # FFmpeg GPU encoder (NVENC) — opt-in via env
    use_gpu_encoder: bool = False
    gpu_encoder_preset: str = "p4"  # p1=fastest .. p7=slowest/quality
    gpu_encoder_cq: int = 23  # NVENC quality, lower=better (0-51)
    local_videos_path_str: str = "/local_videos"
    local_output_path_str: str = "/local_output"
    # MinIO retention sweep (ship DARK: disabled + dry-run by default).
    minio_retention_enabled: bool = False
    retention_dry_run: bool = True
    # 7-day retention window (user-chosen). MUST exceed celery_task_time_limit_seconds so a
    # mid-render upload is never age-eligible.
    processed_retention_max_age_hours: int = 168
    processed_retention_max_total_gb: int = 40
    downloads_cache_max_age_hours: int = 168
    cache_retention_max_age_hours: int = 720
    retention_owned_prefixes: str = "processed/,downloads/,cache/"
    # Rumble/Cloudflare bypass via FlareSolverr (headless Cloudflare-challenge solver).
    # Empty url = disabled (kill-switch). On a Rumble HTTP 403 the downloader solves the
    # challenge, takes the cf_clearance cookies + the matching User-Agent, and retries yt-dlp once.
    flaresolverr_url: str = ""  # e.g. http://flaresolverr:8191/v1
    flaresolverr_timeout_ms: int = 60000
    # Optional outbound proxy for yt-dlp (datacenter-IP reputation fallback). Empty = disabled.
    http_proxy_url: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"

    def model_post_init(self, __context: object) -> None:
        if self.app_env.lower() == "production" and self.jwt_secret == "change-me-in-production":
            raise ValueError("JWT_SECRET must be changed in production")

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def downloads_path(self) -> Path:
        return Path(self.storage_path) / "downloads"

    @property
    def processed_path(self) -> Path:
        return Path(self.storage_path) / "processed"

    @property
    def temp_path(self) -> Path:
        return Path(self.storage_path) / "temp"

    @property
    def cache_path(self) -> Path:
        return Path(self.storage_path) / "cache"

    @property
    def footage_library_path(self) -> Path:
        return Path(self.storage_path) / "footage_library"

    @property
    def local_videos_path(self) -> Path:
        return Path(self.local_videos_path_str)

    @property
    def local_output_path(self) -> Path:
        return Path(self.local_output_path_str)


settings = Settings()

for p in [
    settings.downloads_path,
    settings.processed_path,
    settings.temp_path,
    settings.cache_path,
    settings.footage_library_path,
]:
    p.mkdir(parents=True, exist_ok=True)
