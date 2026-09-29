import asyncio
import hashlib
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import redis as redis_lib
from celery import Celery
from celery.schedules import crontab
from celery.signals import task_revoked
from config import settings
from models.schemas import PostItem, SavedPostCollection, TranscriptSegment
from services.analyzer import MomentAnalyzer
from services.caption_renderer import CaptionRenderer
from services.cutter import VideoCutter
from services.downloader import RumbleBlockedError, VideoDownloader
from services.footage_library import FootageLibrary
from services.gpu_gate import gpu_slot, release_gpu_slots
from services.post_generator import PostGenerator
from services.reframer import SmartReframer
from services.storage import StorageFullError
from services.subtitle_extractor import SubtitleExtractor
from services.transcriber import AudioTranscriber
from utils.helpers import cleanup_old_files

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

celery_app = Celery(
    "videoshorts",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_track_started=True,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    result_expires=settings.celery_result_expires_seconds,
    worker_prefetch_multiplier=1,
    # Safety nets so one hung ffmpeg/yt-dlp/decode cannot wedge a 2-slot pool forever.
    task_time_limit=settings.celery_task_time_limit_seconds,  # hard SIGKILL
    task_soft_time_limit=settings.celery_task_soft_time_limit_seconds,  # raises into pipeline try/except first
    task_acks_late=True,  # redeliver on worker crash (needs the idempotency guard below)
    task_reject_on_worker_lost=True,
    worker_max_tasks_per_child=settings.celery_max_tasks_per_child,  # bound CUDA/Python memory growth
    beat_schedule={
        "cleanup-old-files": {
            "task": "cleanup_files",
            "schedule": crontab(minute=0, hour=f"*/{settings.cleanup_interval_hours}"),
        },
        "minio-retention": {
            "task": "minio_retention",
            "schedule": crontab(minute=30, hour="*/6"),
        },
    },
)

_redis = redis_lib.from_url(settings.redis_url)

STORAGE_FULL_MSG = (
    "Хранилище переполнено — закончилось место на сервере. "
    "Это проблема сервера, а не ваших настроек. "
    "Обратитесь к администратору или повторите попытку позже."
)

RUMBLE_BLOCKED_MSG = (
    "Не удалось скачать видео с Rumble: сайт защищён Cloudflare и заблокировал запрос. "
    "Попробуйте позже или другое видео. Это ограничение источника, а не ваших настроек."
)


def _release_batch_slot(job_id: str) -> None:
    """Release any local-batch slot held by job_id. Idempotent; safe to call more than once."""
    if settings.local_batch_concurrency <= 0:
        return
    for i in range(settings.local_batch_concurrency):
        key = f"local_batch:slot:{i}"
        holder = _redis.get(key)
        if holder and holder.decode() == job_id:
            _redis.delete(key)


@task_revoked.connect
def _release_slot_on_revoke(request=None, **_kwargs):
    """`revoke --terminate` SIGTERMs the child mid-task, so the `finally` slot release in
    _process_video_async may never run, leaving the slot held until its TTL (deadlocking the
    next batch). This fires in the MainProcess on revoke and frees the slot reliably."""
    job_id = getattr(request, "id", None)
    if job_id:
        _release_batch_slot(job_id)
        release_gpu_slots(job_id)


@celery_app.task(name="cleanup_files")
def cleanup_files():
    max_age = settings.file_max_age_hours

    # Age-based cleanup of LOCAL working files only. We deliberately do NOT delete
    # MinIO objects or Redis job state here: the previous "if local folder missing ->
    # delete processed/{folder}/ in MinIO" heuristic destroyed shorts of local-folder
    # batch jobs (whose output never lives under processed_path), with no age guard.
    # MinIO retention, if needed, must be a bucket lifecycle rule — not this task.
    for d in [settings.processed_path, settings.downloads_path, settings.temp_path, settings.cache_path]:
        if d.exists():
            cleanup_old_files(d, max_age)

    logger.info(f"Cleanup completed: max_age={max_age}h")


@celery_app.task(name="minio_retention")
def minio_retention():
    """Age- and size-based retention sweep over MinIO objects we own.

    Ships DARK behind two flags: does nothing unless ``minio_retention_enabled`` and
    only logs (never deletes) while ``retention_dry_run`` is True. Never touches
    ``footage_library/`` and never deletes processed/ folders for jobs still live in
    Redis (the per-folder newest-object age must also exceed the processed threshold,
    which is > celery_task_time_limit_seconds, so a mid-render upload is never eligible).
    """
    from services.storage import storage

    if not settings.minio_retention_enabled or not storage.enabled:
        return

    owned = tuple(p.strip() for p in settings.retention_owned_prefixes.split(",") if p.strip())

    def _is_owned(key: str) -> bool:
        return key.startswith(owned) and not key.startswith("footage_library/")

    deleted = 0
    would_delete = 0

    def _safe_delete(key: str) -> None:
        nonlocal deleted, would_delete
        if not _is_owned(key):
            logger.error(f"[retention] refusing to delete non-owned key: {key}")
            return
        if settings.retention_dry_run:
            logger.info(f"[retention] would delete: {key}")
            would_delete += 1
            return
        if storage.delete(key):
            deleted += 1
        else:
            logger.warning(f"[retention] delete failed: {key}")

    # Build the set of live processed-folder names: job_id AND output_folder_name from
    # each job:*:state. JSON errors are treated as live (fail-safe — never delete on doubt).
    live_folders: set[str] = set()
    for raw_key in _redis.scan_iter("job:*:state"):
        key_str = raw_key.decode() if isinstance(raw_key, bytes) else raw_key
        parts = key_str.split(":")
        if len(parts) >= 3:
            live_folders.add(parts[1])
        raw = _redis.get(raw_key)
        if not raw:
            continue
        try:
            state = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
            folder = state.get("output_folder_name")
            if folder:
                live_folders.add(folder)
        except (json.JSONDecodeError, AttributeError):
            # Can't parse — assume live and skip any folder we'd guess from this key.
            continue

    now = datetime.now(UTC)
    processed_max_age = timedelta(hours=settings.processed_retention_max_age_hours)

    # Group processed/ objects by their immediate folder under processed/.
    processed_objs = storage.list_objects("processed/")
    folders: dict[str, list[dict]] = {}
    for obj in processed_objs:
        rel = obj["key"][len("processed/") :]
        folder = rel.split("/", 1)[0] if "/" in rel else rel
        if not folder:
            continue
        folders.setdefault(folder, []).append(obj)

    def _newest(objs: list[dict]) -> datetime | None:
        stamps = [o["last_modified"] for o in objs if o.get("last_modified")]
        return max(stamps) if stamps else None

    # Orphan processed/<folder>/ deletion: folder not live AND newest object too old.
    orphan_folders: dict[str, list[dict]] = {}
    for folder, objs in folders.items():
        if folder in live_folders:
            continue
        newest = _newest(objs)
        if newest is None:
            continue
        if now - newest > processed_max_age:
            orphan_folders[folder] = objs
            for obj in objs:
                _safe_delete(obj["key"])

    # Age-based deletion for downloads/ and cache/.
    for prefix, max_age_hours in (
        ("downloads/", settings.downloads_cache_max_age_hours),
        ("cache/", settings.cache_retention_max_age_hours),
    ):
        max_age = timedelta(hours=max_age_hours)
        for obj in storage.list_objects(prefix):
            lm = obj.get("last_modified")
            if lm and now - lm > max_age:
                _safe_delete(obj["key"])

    # Size-cap backstop on processed/ (orphans only, oldest-first) if over the GB cap.
    total_bytes = sum(o.get("size", 0) for o in processed_objs)
    processed_start_gib = total_bytes / 1024**3
    cap_bytes = settings.processed_retention_max_total_gb * 1024**3
    if total_bytes > cap_bytes:
        # Oldest-first across orphan folders, skipping anything already age-deleted above.
        remaining: list[dict] = []
        for folder, objs in folders.items():
            if folder in live_folders or folder in orphan_folders:
                continue
            remaining.extend(objs)
        remaining.sort(key=lambda o: o.get("last_modified") or now)
        for obj in remaining:
            if total_bytes <= cap_bytes:
                break
            _safe_delete(obj["key"])
            total_bytes -= obj.get("size", 0)

    logger.info(
        f"[retention] done: processed_at_start={processed_start_gib:.1f}GiB objects={len(processed_objs)} "
        f"deleted={deleted} would_delete={would_delete} "
        f"(age>{settings.processed_retention_max_age_hours}h cap={settings.processed_retention_max_total_gb}GiB "
        f"dry_run={settings.retention_dry_run})"
    )


STEPS = [
    {"id": "download", "label": "Скачивание видео"},
    {"id": "transcribe", "label": "Транскрипция аудио"},
    {"id": "analyze", "label": "AI-анализ моментов"},
    {"id": "cut", "label": "Нарезка шортсов"},
    {"id": "reframe", "label": "AI рефрейминг"},
    {"id": "render", "label": "Рендеринг субтитров"},
    {"id": "publish", "label": "Публикация"},
]

SHORTS_STEPS = STEPS

POSTS_STEPS = [
    {"id": "download", "label": "Скачивание видео"},
    {"id": "transcribe", "label": "Транскрипция аудио"},
    {"id": "generate_posts", "label": "Генерация постов"},
]

BOTH_STEPS = [
    {"id": "download", "label": "Скачивание видео"},
    {"id": "transcribe", "label": "Транскрипция аудио"},
    {"id": "analyze", "label": "AI-анализ моментов"},
    {"id": "generate_posts", "label": "Генерация постов"},
    {"id": "cut", "label": "Нарезка шортсов"},
    {"id": "reframe", "label": "AI рефрейминг"},
    {"id": "render", "label": "Рендеринг субтитров"},
    {"id": "publish", "label": "Публикация"},
]


def _build_steps(active_id: str, detail: str = None, done_ids: list = None, steps: list = None) -> list:
    steps = steps or STEPS
    done_ids = done_ids or []
    result = []
    for s in steps:
        if s["id"] in done_ids:
            result.append({**s, "status": "done"})
        elif s["id"] == active_id:
            result.append({**s, "status": "active", "detail": detail})
        else:
            result.append({**s, "status": "pending"})
    return result


def update_job_state(job_id: str, status: str, progress: int, message: str, **kwargs):
    key = f"job:{job_id}:state"
    raw = _redis.get(key)
    if raw:
        data = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    else:
        data = {}
    data.update(
        {
            "status": status,
            "progress": progress,
            "message": message,
            **kwargs,
        }
    )
    _redis.setex(key, settings.job_state_ttl_seconds, json.dumps(data))
    if status in ("done", "error"):
        # Keep the admission-control active set accurate (JobService.ACTIVE_JOBS_KEY).
        _redis.srem("jobs:active", job_id)


def _write_posts_to_state(job_id: str, posts: list[PostItem]):
    key = f"job:{job_id}:state"
    raw = _redis.get(key)
    if raw:
        data = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    else:
        data = {}
    data["posts"] = [p.model_dump() for p in posts]
    _redis.setex(key, settings.job_state_ttl_seconds, json.dumps(data))


def _write_video_title_to_state(job_id: str, video_title: str | None):
    key = f"job:{job_id}:state"
    raw = _redis.get(key)
    if raw:
        data = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    else:
        data = {}
    data["video_title"] = video_title
    _redis.setex(key, settings.job_state_ttl_seconds, json.dumps(data))


def _save_posts_collection(job_id: str, username: str, posts: list[PostItem]) -> str:
    collection_id = str(uuid4())
    video_title = None
    key = f"job:{job_id}:state"
    raw = _redis.get(key)
    if raw:
        data = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
        video_title = data.get("video_title")

    collection = SavedPostCollection(
        id=collection_id,
        username=username,
        video_title=video_title or "",
        posts=posts,
        created_at=datetime.now(UTC).isoformat(),
        job_id=job_id,
    )
    _redis.hset(f"posts:{username}", collection_id, json.dumps(collection.model_dump()))
    return collection_id


async def _transcribe_with_singleflight(job_id, language, video_path, transcriber, cache_key, cache_file, cache_s3_key):
    """Transcribe with a Redis single-flight lock keyed on the transcription cache_key, so two
    concurrent same-URL jobs don't both run Whisper on the scarce GPU. The job that loses the race
    waits, then reads the winner's result from the cache instead of re-transcribing.
    """
    from services.storage import storage

    def _read_cache() -> str | None:
        if cache_file.exists():
            return cache_file.read_text(encoding="utf-8")
        if storage.enabled:
            raw = storage.download_bytes(cache_s3_key)
            if raw:
                return raw.decode("utf-8")
        return None

    sf_lock = f"lock:transcribe:{cache_key}"
    while not _redis.set(sf_lock, job_id, nx=True, ex=settings.transcription_lock_ttl_seconds):
        # Another job is transcribing this URL — wait, then take its cached result.
        await asyncio.sleep(2)
        data = _read_cache()
        if data:
            try:
                return [TranscriptSegment(**s) for s in json.loads(data)]
            except Exception:
                pass

    try:
        # Re-check under the lock: the previous holder may have written the cache between our
        # cache-miss and acquiring the lock.
        data = _read_cache()
        if data:
            try:
                return [TranscriptSegment(**s) for s in json.loads(data)]
            except Exception:
                pass

        segments = await transcriber.transcribe(video_path, language, job_id=job_id)
        try:
            cache_json = json.dumps([s.model_dump() for s in segments], ensure_ascii=False)
            cache_file.write_text(cache_json, encoding="utf-8")
            if storage.enabled:
                storage.upload_bytes(cache_json.encode("utf-8"), cache_s3_key)
            logger.info(f"[{job_id}] Транскрипция сохранена в кэш")
        except Exception as e:
            logger.warning(f"[{job_id}] Не удалось сохранить кэш: {e}")
        return segments
    finally:
        val = _redis.get(sf_lock)
        if val and (val.decode() if isinstance(val, bytes) else val) == job_id:
            _redis.delete(sf_lock)


@celery_app.task(bind=True, name="process_video")
def process_video(self, job_id: str, url: str, options: dict):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        result = loop.run_until_complete(_process_video_async(job_id, url, options, task=self))
        return result
    finally:
        loop.close()


LOCAL_BATCH_SLOT_TTL = 7200  # seconds; auto-expires a slot if a worker crashes holding it


async def _process_video_async(job_id: str, url: str, options: dict, task=None):
    # Stop sentinel: a dedicated key (not :state, which the pipeline's error handler overwrites)
    # so acks_late redelivery AND task.retry requeue of a stopped job are both short-circuited.
    if _redis.exists(f"job:{job_id}:stopped"):
        logger.info(f"[{job_id}] Остановлен — пропуск")
        return {"status": "error", "error": "stopped"}

    # Idempotency: task_acks_late=True can redeliver a task after a worker crash/restart.
    # If this job already finished, don't re-run the whole (GPU-heavy) pipeline.
    existing = _redis.get(f"job:{job_id}:state")
    if existing:
        try:
            st = json.loads(existing.decode() if isinstance(existing, bytes) else existing)
            if st.get("status") == "done":
                logger.info(f"[{job_id}] Уже завершён — пропуск (idempotent redelivery)")
                return {"status": "done", **{k: st[k] for k in ("shorts", "posts") if k in st}}
        except json.JSONDecodeError:
            pass

    local_batch_id = options.get("local_batch_id")
    batch_slot: str | None = None

    # Counting semaphore over N Redis slots: up to settings.local_batch_concurrency local-folder
    # jobs run in parallel (0 = no batch limit, bounded only by CELERY_CONCURRENCY).
    if local_batch_id and settings.local_batch_concurrency > 0:
        for i in range(settings.local_batch_concurrency):
            slot_key = f"local_batch:slot:{i}"
            if _redis.set(slot_key, job_id, nx=True, ex=LOCAL_BATCH_SLOT_TTL):
                batch_slot = slot_key
                break
        if batch_slot is None:
            # No free slot: requeue via Celery (releasing this worker slot) instead of
            # busy-waiting in-task, which would tie up 1 of only CELERY_CONCURRENCY slots
            # and can stall batches larger than the slot count.
            update_job_state(job_id, "pending", 0, "В очереди локального батча, ожидание...")
            if task is not None:
                raise task.retry(countdown=5, max_retries=None)
            # Fallback when not bound to a Celery task (e.g. direct call): cooperative wait.
            while batch_slot is None:
                await asyncio.sleep(2)
                for i in range(settings.local_batch_concurrency):
                    slot_key = f"local_batch:slot:{i}"
                    if _redis.set(slot_key, job_id, nx=True, ex=LOCAL_BATCH_SLOT_TTL):
                        batch_slot = slot_key
                        break

    try:
        output_mode = options.get("output_mode", "shorts")
        if output_mode == "posts":
            return await _pipeline_posts(job_id, url, options)
        if output_mode == "both":
            return await _pipeline_both(job_id, url, options)
        return await _pipeline_shorts(job_id, url, options)
    finally:
        if batch_slot is not None:
            _release_batch_slot(job_id)


async def _pipeline_shorts(job_id: str, url: str, options: dict):
    downloader = VideoDownloader(settings.downloads_path)
    transcriber = AudioTranscriber(settings.whisper_model)
    analyzer = MomentAnalyzer()
    subtitle_extractor = SubtitleExtractor()
    done_steps = []
    steps = SHORTS_STEPS

    try:
        # === ШАГ 1: Скачивание (или использование готового файла) ===
        skip_download = options.get("skip_download", False)
        provided_video_path = options.get("video_path")

        if skip_download and provided_video_path:
            video_path = Path(provided_video_path)
            update_job_state(
                job_id,
                "downloading",
                20,
                "Используем готовый файл",
                steps=_build_steps("download", "Готовый файл ✓", done_steps, steps),
            )
            logger.info(f"[{job_id}] Используем готовый файл: {video_path}")
            done_steps.append("download")
        else:
            # NB: НЕ стираем общую папку downloads/ здесь — конкурентный джоб удалил бы
            # недокачанный файл этого джоба. GC делает возрастной cleanup_files +
            # delete_source_after_processing; кеш {url_hash} намеренно сохраняется для переиспользования.

            def on_download_progress(percent):
                mapped = 2 + int(percent * 0.18)  # 2-20%
                update_job_state(
                    job_id,
                    "downloading",
                    mapped,
                    f"Скачивание видео... {percent}%",
                    steps=_build_steps("download", f"{percent}%", done_steps, steps),
                )

            update_job_state(
                job_id,
                "downloading",
                2,
                "Скачивание видео...",
                steps=_build_steps("download", "Подготовка...", done_steps, steps),
            )
            logger.info(f"[{job_id}] Скачивание: {url}")

            video_path, video_title = await downloader.download(
                url=url,
                job_id=job_id,
                max_duration=settings.max_video_duration,
                progress_callback=on_download_progress,
            )
            _write_video_title_to_state(job_id, video_title)
            done_steps.append("download")
            logger.info(f"[{job_id}] Видео скачано: {video_path}")

        # === ШАГ 2: Транскрипция (с кэшем) ===
        language = options.get("language", "auto")
        cache_key = hashlib.md5(f"{url}:{language}".encode()).hexdigest()
        cache_file = settings.cache_path / f"{cache_key}.json"
        cache_s3_key = f"cache/{cache_key}.json"

        from services.storage import storage

        segments = None
        # Try subtitle extraction first
        if url:
            update_job_state(
                job_id,
                "transcribing",
                22,
                "Попытка извлечь субтитры...",
                steps=_build_steps("transcribe", "Извлечение субтитров...", done_steps, steps),
            )
            segments = await subtitle_extractor.extract(url, language if language != "auto" else "en")
            if segments:
                logger.info(f"[{job_id}] Субтитры извлечены: {len(segments)} сегментов")
                update_job_state(
                    job_id,
                    "transcribing",
                    44,
                    f"Субтитры: {len(segments)} сегментов",
                    steps=_build_steps("transcribe", f"{len(segments)} сегментов", done_steps, steps),
                )

        # If subtitles failed, try cache then Whisper
        if segments is None:
            cached_data = None
            if cache_file.exists():
                cached_data = cache_file.read_text(encoding="utf-8")
            elif storage.enabled:
                raw = storage.download_bytes(cache_s3_key)
                if raw:
                    cached_data = raw.decode("utf-8")

            if cached_data:
                try:
                    cached = json.loads(cached_data)
                    segments = [TranscriptSegment(**s) for s in cached]
                    logger.info(f"[{job_id}] Транскрипция из кэша: {len(segments)} сегментов")
                    update_job_state(
                        job_id,
                        "transcribing",
                        44,
                        f"Транскрипция из кэша: {len(segments)} сегментов",
                        steps=_build_steps("transcribe", "Из кэша ✓", done_steps, steps),
                    )
                except Exception as e:
                    logger.warning(f"[{job_id}] Ошибка чтения кэша: {e}")
                    segments = None

            if segments is None:
                update_job_state(
                    job_id,
                    "transcribing",
                    22,
                    "Транскрипция аудио...",
                    steps=_build_steps("transcribe", "Whisper обрабатывает...", done_steps, steps),
                )
                logger.info(f"[{job_id}] Транскрипция...")
                segments = await _transcribe_with_singleflight(
                    job_id, language, video_path, transcriber, cache_key, cache_file, cache_s3_key
                )

        done_steps.append("transcribe")
        logger.info(f"[{job_id}] Транскрипция: {len(segments)} сегментов")

        if not segments:
            raise ValueError("Транскрипция не дала результатов. Возможно, видео без речи.")

        update_job_state(
            job_id,
            "transcribing",
            44,
            f"Транскрипция завершена: {len(segments)} сегментов",
            steps=_build_steps("transcribe", f"{len(segments)} сегментов", done_steps, steps),
        )

        # === ШАГ 3: Анализ моментов ===
        srt_timecodes = options.get("srt_timecodes")
        if srt_timecodes:
            from models.schemas import VideoMoment

            moments = []
            for i, tc in enumerate(srt_timecodes):
                moments.append(
                    VideoMoment(
                        start=float(tc["start"]),
                        end=float(tc["end"]),
                        title=tc.get("title", f"Клип {i + 1}"),
                        description="",
                        score=10,
                    )
                )
            update_job_state(
                job_id,
                "analyzing",
                55,
                f"Использованы SRT таймкоды: {len(moments)} клипов",
                steps=_build_steps("analyze", f"{len(moments)} из SRT", done_steps, steps),
            )
            logger.info(f"[{job_id}] SRT таймкоды: {len(moments)} клипов")
        else:
            update_job_state(
                job_id,
                "analyzing",
                46,
                "AI анализирует лучшие моменты...",
                steps=_build_steps("analyze", "GPT-4o-mini думает...", done_steps, steps),
            )
            logger.info(f"[{job_id}] Анализ моментов...")

            moments = await analyzer.analyze(
                segments=segments,
                max_moments=options.get("max_shorts", settings.max_shorts),
                min_duration=options.get("min_duration", settings.min_short_duration),
                max_duration=options.get("max_duration", settings.max_short_duration),
                video_path=video_path,
            )
            found_count = len(moments)
            update_job_state(
                job_id,
                "analyzing",
                55,
                f"Найдено: {found_count} моментов",
                steps=_build_steps("analyze", f"Найдено: {found_count}", done_steps, steps),
            )
            logger.info(f"[{job_id}] Найдено: {found_count} моментов")
        done_steps.append("analyze")

        if not moments:
            raise ValueError("Не удалось выделить интересные моменты из видео.")

        logger.info(f"[{job_id}] Выбрано {len(moments)} моментов")

        # === ШАГ 4-6: Нарезка, рефрейминг, рендеринг ===
        shorts = await _render_shorts(job_id, url, video_path, moments, segments, options, done_steps, steps)

        update_job_state(
            job_id,
            "done",
            100,
            f"Готово! Создано {len(shorts)} шортсов",
            steps=_build_steps("done", None, done_steps, steps),
            shorts=shorts,
        )
        logger.info(f"[{job_id}] Готово! {len(shorts)} шортсов")

        return {"status": "done", "shorts": shorts}

    except RumbleBlockedError:
        logger.error(f"[{job_id}] Rumble заблокирован Cloudflare (403)")
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {RUMBLE_BLOCKED_MSG}",
            error=RUMBLE_BLOCKED_MSG,
            steps=_build_steps("error", RUMBLE_BLOCKED_MSG, done_steps, steps),
        )
        raise
    except StorageFullError:
        logger.error(f"[{job_id}] Хранилище переполнено")
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {STORAGE_FULL_MSG}",
            error=STORAGE_FULL_MSG,
            steps=_build_steps("error", STORAGE_FULL_MSG, done_steps, steps),
        )
        raise
    except Exception as e:
        logger.error(f"[{job_id}] Ошибка: {e}", exc_info=True)
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {str(e)}",
            error=str(e),
            steps=_build_steps("error", str(e), done_steps, steps),
        )
        raise


async def _pipeline_posts(job_id: str, url: str, options: dict):
    transcriber = AudioTranscriber(settings.whisper_model)
    post_generator = PostGenerator()
    subtitle_extractor = SubtitleExtractor()
    done_steps = []
    steps = POSTS_STEPS

    try:
        skip_download = options.get("skip_download", False)
        provided_video_path = options.get("video_path")
        language = options.get("language", "auto")

        # === ШАГ 1-2: Транскрипция (субтитры → кэш → Whisper) ===
        segments = None
        video_path = None

        # Try subtitle extraction first
        if url:
            update_job_state(
                job_id,
                "transcribing",
                22,
                "Попытка извлечь субтитры...",
                steps=_build_steps("transcribe", "Извлечение субтитров...", done_steps, steps),
            )
            segments = await subtitle_extractor.extract(url, language if language != "auto" else "en")
            if segments:
                logger.info(f"[{job_id}] Субтитры извлечены: {len(segments)} сегментов")
                update_job_state(
                    job_id,
                    "transcribing",
                    44,
                    f"Субтитры: {len(segments)} сегментов",
                    steps=_build_steps("transcribe", f"{len(segments)} сегментов", done_steps, steps),
                )

        if segments is None:
            # Need audio for Whisper
            if skip_download and provided_video_path:
                video_path = Path(provided_video_path)
                update_job_state(
                    job_id,
                    "transcribing",
                    15,
                    "Используем готовый файл",
                    steps=_build_steps("download", "Готовый файл ✓", done_steps, steps),
                )
                logger.info(f"[{job_id}] Используем готовый файл: {video_path}")
                done_steps.append("download")
            else:
                # NB: НЕ стираем общую папку downloads/ (см. _pipeline_shorts) — гонка с конкурентным джобом.
                downloader = VideoDownloader(settings.downloads_path)

                def on_download_progress(percent):
                    mapped = 2 + int(percent * 0.18)
                    update_job_state(
                        job_id,
                        "transcribing",
                        mapped,
                        f"Скачивание аудио... {percent}%",
                        steps=_build_steps("download", f"{percent}%", done_steps, steps),
                    )

                update_job_state(
                    job_id,
                    "transcribing",
                    2,
                    "Скачивание аудио...",
                    steps=_build_steps("download", "Скачивание...", done_steps, steps),
                )
                logger.info(f"[{job_id}] Скачивание аудио: {url}")

                video_path, video_title = await downloader.download_audio(
                    url=url,
                    job_id=job_id,
                    progress_callback=on_download_progress,
                )
                _write_video_title_to_state(job_id, video_title)
                done_steps.append("download")
                logger.info(f"[{job_id}] Аудио скачано: {video_path}")

            # Check cache
            cache_key = hashlib.md5(f"{url}:{language}".encode()).hexdigest()
            cache_file = settings.cache_path / f"{cache_key}.json"
            cache_s3_key = f"cache/{cache_key}.json"

            from services.storage import storage

            cached_data = None
            if cache_file.exists():
                cached_data = cache_file.read_text(encoding="utf-8")
            elif storage.enabled:
                raw = storage.download_bytes(cache_s3_key)
                if raw:
                    cached_data = raw.decode("utf-8")

            if cached_data:
                try:
                    cached = json.loads(cached_data)
                    segments = [TranscriptSegment(**s) for s in cached]
                    logger.info(f"[{job_id}] Транскрипция из кэша: {len(segments)} сегментов")
                    update_job_state(
                        job_id,
                        "transcribing",
                        44,
                        f"Транскрипция из кэша: {len(segments)} сегментов",
                        steps=_build_steps("transcribe", "Из кэша ✓", done_steps, steps),
                    )
                except Exception as e:
                    logger.warning(f"[{job_id}] Ошибка чтения кэша: {e}")
                    segments = None

            if segments is None:
                update_job_state(
                    job_id,
                    "transcribing",
                    22,
                    "Транскрипция аудио...",
                    steps=_build_steps("transcribe", "Whisper обрабатывает...", done_steps, steps),
                )
                logger.info(f"[{job_id}] Транскрипция...")
                segments = await _transcribe_with_singleflight(
                    job_id, language, video_path, transcriber, cache_key, cache_file, cache_s3_key
                )
        else:
            # Subtitles succeeded — no download needed, mark as done
            update_job_state(
                job_id,
                "transcribing",
                25,
                "Субтитры извлечены, скачивание не требуется",
                steps=_build_steps("download", "Субтитры доступны ✓", done_steps, steps),
            )
            done_steps.append("download")

        done_steps.append("transcribe")
        logger.info(f"[{job_id}] Транскрипция: {len(segments)} сегментов")

        if not segments:
            raise ValueError("Транскрипция не дала результатов. Возможно, видео без речи.")

        update_job_state(
            job_id,
            "transcribing",
            44,
            f"Транскрипция завершена: {len(segments)} сегментов",
            steps=_build_steps("transcribe", f"{len(segments)} сегментов", done_steps, steps),
        )

        # === ШАГ 3: Генерация постов ===
        update_job_state(
            job_id,
            "analyzing",
            55,
            "Генерация постов...",
            steps=_build_steps("generate_posts", "GPT-4o-mini пишет...", done_steps, steps),
        )
        logger.info(f"[{job_id}] Генерация постов...")
        post_footer = options.get("post_footer")
        posts = await post_generator.generate_posts(segments, moments=None, post_footer=post_footer, language=language)
        done_steps.append("generate_posts")

        username = options.get("username", "")
        collection_id = _save_posts_collection(job_id, username, posts)

        update_job_state(
            job_id,
            "done",
            100,
            f"Готово! Создано {len(posts)} постов",
            steps=_build_steps("done", None, done_steps, steps),
            posts=[p.model_dump() for p in posts],
            post_collection_id=collection_id,
        )
        logger.info(f"[{job_id}] Готово! {len(posts)} постов")

        return {"status": "done", "posts": [p.model_dump() for p in posts]}

    except RumbleBlockedError:
        logger.error(f"[{job_id}] Rumble заблокирован Cloudflare (403)")
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {RUMBLE_BLOCKED_MSG}",
            error=RUMBLE_BLOCKED_MSG,
            steps=_build_steps("error", RUMBLE_BLOCKED_MSG, done_steps, steps),
        )
        raise
    except StorageFullError:
        logger.error(f"[{job_id}] Хранилище переполнено")
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {STORAGE_FULL_MSG}",
            error=STORAGE_FULL_MSG,
            steps=_build_steps("error", STORAGE_FULL_MSG, done_steps, steps),
        )
        raise
    except Exception as e:
        logger.error(f"[{job_id}] Ошибка: {e}", exc_info=True)
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {str(e)}",
            error=str(e),
            steps=_build_steps("error", str(e), done_steps, steps),
        )
        raise


async def _pipeline_both(job_id: str, url: str, options: dict):
    downloader = VideoDownloader(settings.downloads_path)
    transcriber = AudioTranscriber(settings.whisper_model)
    analyzer = MomentAnalyzer()
    post_generator = PostGenerator()
    subtitle_extractor = SubtitleExtractor()
    done_steps = []
    steps = BOTH_STEPS

    try:
        skip_download = options.get("skip_download", False)
        provided_video_path = options.get("video_path")
        language = options.get("language", "auto")

        # === ШАГ 1: Параллельное скачивание и извлечение субтитров ===
        segments = None
        video_path = None

        if skip_download and provided_video_path:
            video_path = Path(provided_video_path)
            update_job_state(
                job_id,
                "transcribing",
                20,
                "Используем готовый файл",
                steps=_build_steps("download", "Готовый файл ✓", done_steps, steps),
            )
            logger.info(f"[{job_id}] Используем готовый файл: {video_path}")
            done_steps.append("download")
            segments = await subtitle_extractor.extract(url, language if language != "auto" else "en")
            if segments:
                logger.info(f"[{job_id}] Субтитры извлечены: {len(segments)} сегментов")
                update_job_state(
                    job_id,
                    "transcribing",
                    44,
                    f"Субтитры: {len(segments)} сегментов",
                    steps=_build_steps("transcribe", f"{len(segments)} сегментов", done_steps, steps),
                )
        else:
            # NB: НЕ стираем общую папку downloads/ здесь — конкурентный джоб удалил бы
            # недокачанный файл этого джоба. GC делает возрастной cleanup_files +
            # delete_source_after_processing; кеш {url_hash} намеренно сохраняется для переиспользования.

            def on_download_progress(percent):
                mapped = 2 + int(percent * 0.18)
                update_job_state(
                    job_id,
                    "downloading",
                    mapped,
                    f"Скачивание видео... {percent}%",
                    steps=_build_steps("download", f"{percent}%", done_steps, steps),
                )

            update_job_state(
                job_id,
                "downloading",
                2,
                "Скачивание видео...",
                steps=_build_steps("download", "Подготовка...", done_steps, steps),
            )
            logger.info(f"[{job_id}] Скачивание: {url}")

            async def _download():
                return await downloader.download(
                    url=url,
                    job_id=job_id,
                    max_duration=settings.max_video_duration,
                    progress_callback=on_download_progress,
                )

            async def _extract_subs():
                return await subtitle_extractor.extract(url, language if language != "auto" else "en")

            video_path_tuple, segments = await asyncio.gather(_download(), _extract_subs())
            video_path, video_title = video_path_tuple
            _write_video_title_to_state(job_id, video_title)
            done_steps.append("download")
            if segments:
                logger.info(f"[{job_id}] Субтитры извлечены: {len(segments)} сегментов")
                update_job_state(
                    job_id,
                    "transcribing",
                    44,
                    f"Субтитры: {len(segments)} сегментов",
                    steps=_build_steps("transcribe", f"{len(segments)} сегментов", done_steps, steps),
                )

        # === ШАГ 2: Транскрипция (кэш → Whisper, если субтитры не удались) ===
        if segments is None:
            cache_key = hashlib.md5(f"{url}:{language}".encode()).hexdigest()
            cache_file = settings.cache_path / f"{cache_key}.json"
            cache_s3_key = f"cache/{cache_key}.json"

            from services.storage import storage

            cached_data = None
            if cache_file.exists():
                cached_data = cache_file.read_text(encoding="utf-8")
            elif storage.enabled:
                raw = storage.download_bytes(cache_s3_key)
                if raw:
                    cached_data = raw.decode("utf-8")

            if cached_data:
                try:
                    cached = json.loads(cached_data)
                    segments = [TranscriptSegment(**s) for s in cached]
                    logger.info(f"[{job_id}] Транскрипция из кэша: {len(segments)} сегментов")
                    update_job_state(
                        job_id,
                        "transcribing",
                        44,
                        f"Транскрипция из кэша: {len(segments)} сегментов",
                        steps=_build_steps("transcribe", "Из кэша ✓", done_steps, steps),
                    )
                except Exception as e:
                    logger.warning(f"[{job_id}] Ошибка чтения кэша: {e}")
                    segments = None

            if segments is None:
                update_job_state(
                    job_id,
                    "transcribing",
                    22,
                    "Транскрипция аудио...",
                    steps=_build_steps("transcribe", "Whisper обрабатывает...", done_steps, steps),
                )
                logger.info(f"[{job_id}] Транскрипция...")
                segments = await _transcribe_with_singleflight(
                    job_id, language, video_path, transcriber, cache_key, cache_file, cache_s3_key
                )

        done_steps.append("transcribe")
        logger.info(f"[{job_id}] Транскрипция: {len(segments)} сегментов")

        if not segments:
            raise ValueError("Транскрипция не дала результатов. Возможно, видео без речи.")

        update_job_state(
            job_id,
            "transcribing",
            44,
            f"Транскрипция завершена: {len(segments)} сегментов",
            steps=_build_steps("transcribe", f"{len(segments)} сегментов", done_steps, steps),
        )

        # === ШАГ 3: Анализ моментов ===
        srt_timecodes = options.get("srt_timecodes")
        if srt_timecodes:
            from models.schemas import VideoMoment

            moments = []
            for i, tc in enumerate(srt_timecodes):
                moments.append(
                    VideoMoment(
                        start=float(tc["start"]),
                        end=float(tc["end"]),
                        title=tc.get("title", f"Клип {i + 1}"),
                        description="",
                        score=10,
                    )
                )
            update_job_state(
                job_id,
                "analyzing",
                55,
                f"Использованы SRT таймкоды: {len(moments)} клипов",
                steps=_build_steps("analyze", f"{len(moments)} из SRT", done_steps, steps),
            )
            logger.info(f"[{job_id}] SRT таймкоды: {len(moments)} клипов")
        else:
            update_job_state(
                job_id,
                "analyzing",
                46,
                "AI анализирует лучшие моменты...",
                steps=_build_steps("analyze", "GPT-4o-mini думает...", done_steps, steps),
            )
            logger.info(f"[{job_id}] Анализ моментов...")

            moments = await analyzer.analyze(
                segments=segments,
                max_moments=options.get("max_shorts", settings.max_shorts),
                min_duration=options.get("min_duration", settings.min_short_duration),
                max_duration=options.get("max_duration", settings.max_short_duration),
                video_path=video_path,
            )
            found_count = len(moments)
            update_job_state(
                job_id,
                "analyzing",
                55,
                f"Найдено: {found_count} моментов",
                steps=_build_steps("analyze", f"Найдено: {found_count}", done_steps, steps),
            )
            logger.info(f"[{job_id}] Найдено: {found_count} моментов")
        done_steps.append("analyze")

        if not moments:
            raise ValueError("Не удалось выделить интересные моменты из видео.")

        logger.info(f"[{job_id}] Выбрано {len(moments)} моментов")

        # === ШАГ 4-7: Параллельная генерация постов и рендеринг шортсов ===
        async def _generate_posts_task():
            update_job_state(
                job_id,
                "analyzing",
                55,
                "Генерация постов...",
                steps=_build_steps("generate_posts", "GPT-4o-mini пишет...", done_steps, steps),
            )
            logger.info(f"[{job_id}] Генерация постов...")
            post_footer = options.get("post_footer")
            posts = await post_generator.generate_posts(segments, moments, post_footer=post_footer, language=language)
            _write_posts_to_state(job_id, posts)
            username = options.get("username", "")
            collection_id = _save_posts_collection(job_id, username, posts)
            done_steps.append("generate_posts")
            return posts, collection_id

        (posts, collection_id), shorts = await asyncio.gather(
            _generate_posts_task(),
            _render_shorts(job_id, url, video_path, moments, segments, options, done_steps, steps),
        )

        update_job_state(
            job_id,
            "done",
            100,
            f"Готово! Создано {len(shorts)} шортсов и {len(posts)} постов",
            steps=_build_steps("done", None, done_steps, steps),
            shorts=shorts,
            posts=[p.model_dump() for p in posts],
            post_collection_id=collection_id,
        )
        logger.info(f"[{job_id}] Готово! {len(shorts)} шортсов и {len(posts)} постов")

        return {"status": "done", "shorts": shorts, "posts": [p.model_dump() for p in posts]}

    except RumbleBlockedError:
        logger.error(f"[{job_id}] Rumble заблокирован Cloudflare (403)")
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {RUMBLE_BLOCKED_MSG}",
            error=RUMBLE_BLOCKED_MSG,
            steps=_build_steps("error", RUMBLE_BLOCKED_MSG, done_steps, steps),
        )
        raise
    except StorageFullError:
        logger.error(f"[{job_id}] Хранилище переполнено")
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {STORAGE_FULL_MSG}",
            error=STORAGE_FULL_MSG,
            steps=_build_steps("error", STORAGE_FULL_MSG, done_steps, steps),
        )
        raise
    except Exception as e:
        logger.error(f"[{job_id}] Ошибка: {e}", exc_info=True)
        update_job_state(
            job_id,
            "error",
            0,
            f"Ошибка: {str(e)}",
            error=str(e),
            steps=_build_steps("error", str(e), done_steps, steps),
        )
        raise


async def _reframe_clip(
    cutter: VideoCutter, reframe_mode: str, clip_path: Path, vertical_path: Path, job_id: str, i: int
) -> None:
    """Reframe one clip to 9:16.

    blur = the whole frame scaled down over a blurred copy of itself as background.
    track = full-screen 9:16 crop that follows the main person across the clip.
    ai = blur when a face is found, track otherwise. Split-screen is gone: it put a centre
    crop on top and a face crop on the bottom, and on single-camera footage both halves ended
    up showing the same shot — an obvious duplicated frame.

    A SmartReframer() is created here, per clip, instead of once per job: a job's clips render
    concurrently and the MediaPipe detector held by a SmartReframer instance is not thread-safe.
    """
    reframer = SmartReframer()
    clip_w, clip_h = await cutter._get_video_dimensions(clip_path)
    try:
        if clip_h >= clip_w:
            await cutter.convert_to_vertical(clip_path, vertical_path)
            return

        layout = reframe_mode
        if reframe_mode == "ai":
            loop = asyncio.get_event_loop()
            has_face = await loop.run_in_executor(None, reframer.is_talking_head, clip_path)
            if not has_face:
                async with gpu_slot(job_id):
                    face_box = await loop.run_in_executor(None, reframer.detect_face_region, clip_path)
                has_face = face_box is not None
            layout = "blur" if has_face else "track"

        logger.info(f"[{job_id}] Clip {i + 1}: {layout}")

        if layout == "blur":
            await cutter.convert_to_vertical_fit(clip_path, vertical_path)
        else:
            async with gpu_slot(job_id):
                keyframes = await reframer.compute_crop_trajectory(clip_path, clip_w, clip_h)
            crop_filter = reframer.generate_crop_filter(keyframes, clip_w, clip_h)
            await cutter.convert_to_vertical_smart(clip_path, vertical_path, crop_filter)
    except Exception as reframe_err:
        # AI reframe can fail on a single odd/edge-case clip (e.g. ffmpeg crop config).
        # Degrade gracefully to a plain center 9:16 crop so one clip can't fail the job.
        logger.warning(f"[{job_id}] Clip {i + 1}: AI reframe failed ({reframe_err}); falling back to center crop")
        await cutter.convert_to_vertical(clip_path, vertical_path)


async def _render_shorts(
    job_id: str,
    url: str,
    video_path: Path,
    moments: list,
    segments: list,
    options: dict,
    done_steps: list,
    steps: list,
) -> list:
    cutter = VideoCutter(settings.temp_path, settings.processed_path, gpu_holder=job_id)
    renderer = CaptionRenderer()
    reframe_mode = options.get("reframe_mode", "center")

    footage_layout = options.get("footage_layout", "none") or "none"
    footage_category = options.get("footage_category")
    caption_position = options.get("caption_position", "auto") or "auto"
    add_watermark = options.get("add_watermark", True)
    footage_library = None
    footage_session_id = _redis.get(f"job:{job_id}:batch")
    if footage_session_id is None:
        footage_session_id = job_id
    else:
        footage_session_id = (
            footage_session_id.decode() if isinstance(footage_session_id, bytes) else footage_session_id
        )
    if footage_layout != "none":
        footage_library = FootageLibrary(settings.footage_library_path).load()
        if footage_library.is_empty():
            raise RuntimeError(
                f"footage_layout={footage_layout!r} requested, but footage library is empty. "
                "Run `python -m scripts.prepare_footage --source-dir storage/adhd_cut` first."
            )
        logger.info(
            f"[{job_id}] Footage library loaded: layout={footage_layout}, "
            f"category={footage_category or '(any)'}, session={footage_session_id[:8]}…"
        )

    output_folder_name = options.get("output_folder_name") or job_id
    output_root_str = options.get("output_root")
    output_root = Path(output_root_str) if output_root_str else settings.processed_path
    job_output_dir = output_root / output_folder_name
    job_output_dir.mkdir(parents=True, exist_ok=True)
    custom_output = output_root_str is not None or output_folder_name != job_id
    if custom_output:
        # Persist for cleanup_files AND main.py /jobs/{id}/zip + DELETE via
        # JobService.get_job_storage_paths — they read these keys back to find
        # the real MinIO prefix / local dir. Tightening this gate without
        # updating that helper would silently break ZIP/DELETE.
        state_key = f"job:{job_id}:state"
        raw_state = _redis.get(state_key)
        if raw_state:
            try:
                state = json.loads(raw_state.decode() if isinstance(raw_state, bytes) else raw_state)
                state["output_folder_name"] = output_folder_name
                state["output_root"] = str(output_root)
                _redis.setex(state_key, settings.job_state_ttl_seconds, json.dumps(state))
            except json.JSONDecodeError:
                pass

    total_moments = len(moments)
    caption_style = options.get("caption_style", "default")
    add_music = options.get("add_music", "none")
    completed_count = [0]

    async def process_clip(i, moment):
        logger.info(f"[{job_id}] Шортс {i + 1}: {moment.start:.1f}s - {moment.end:.1f}s")

        clip_path = settings.temp_path / f"{job_id}_clip_{i}.mp4"
        vertical_path = settings.temp_path / f"{job_id}_vertical_{i}.mp4"

        if footage_library is not None:
            await cutter.cut_clip(video_path, moment.start, moment.end, clip_path)
            clip_dur = moment.end - moment.start
            footage_path = footage_library.pick(
                duration=clip_dur,
                category=footage_category,
                session_id=footage_session_id,
                redis_client=_redis,
                seed=hash((job_id, i)),
            )
            logger.info(f"[{job_id}] Clip {i + 1}: footage layout={footage_layout!r} footage={footage_path.name}")
            await cutter.convert_to_vertical_with_footage(
                clip_path,
                vertical_path,
                layout=footage_layout,
                footage=footage_path,
            )
        elif reframe_mode in ("ai", "track", "blur"):
            await cutter.cut_clip(video_path, moment.start, moment.end, clip_path)
            await _reframe_clip(cutter, reframe_mode, clip_path, vertical_path, job_id, i)
        else:
            # Default center path: cut + 9:16 in a single encode (no intermediate clip file).
            await cutter.cut_and_convert_to_vertical(video_path, moment.start, moment.end, vertical_path)

        output_filename = f"short_{i + 1}_{_safe_filename(moment.title)}.mp4"
        final_path = job_output_dir / output_filename

        clip_segments = [s for s in segments if s.end > moment.start - 0.1 and s.start < moment.end + 0.1]

        clip_music = add_music
        if add_music == "auto" and moment.mood:
            clip_music = moment.mood

        await renderer.render_captions(
            video_path=vertical_path,
            segments=clip_segments,
            output_path=final_path,
            style=caption_style,
            video_start=moment.start,
            add_music=clip_music,
            hook_text=moment.hook,
            footage_layout=footage_layout,
            caption_position=caption_position,
            add_watermark=add_watermark,
            gpu_holder=job_id,
        )

        clip_path.unlink(missing_ok=True)
        vertical_path.unlink(missing_ok=True)

        completed_count[0] += 1
        pct = 55 + int((completed_count[0] / total_moments) * 40)
        update_job_state(
            job_id,
            "rendering",
            pct,
            f"Готово {completed_count[0]}/{total_moments} шортсов",
            steps=_build_steps(
                "render", f"{completed_count[0]}/{total_moments}", done_steps + ["cut", "reframe"], steps
            ),
        )

        file_size = final_path.stat().st_size if final_path.exists() else 0

        from services.storage import storage

        storage_key = f"processed/{output_folder_name}/{output_filename}"
        if storage.enabled:
            storage.upload(final_path, storage_key)
        if output_root_str and not storage.enabled:
            # Custom output dir — backend has no read access, surface raw path
            # so UI shows it for "open in Explorer". Not browser-streamable.
            video_url = f"file://{final_path}"
        else:
            video_url = f"/files/{storage_key}"

        return {
            "index": i + 1,
            "title": moment.title,
            "description": moment.description,
            "score": moment.score,
            "start": moment.start,
            "end": moment.end,
            "duration": round(moment.end - moment.start, 1),
            "filename": output_filename,
            "url": video_url,
            "file_size": file_size,
        }

    update_job_state(
        job_id,
        "cutting",
        55,
        f"Обработка {total_moments} клипов параллельно...",
        steps=_build_steps("cut", f"0/{total_moments}", done_steps, steps),
    )

    semaphore = asyncio.Semaphore(settings.render_clip_concurrency)

    async def limited_process(i, moment):
        async with semaphore:
            return await process_clip(i, moment)

    results = await asyncio.gather(*[limited_process(i, m) for i, m in enumerate(moments)])
    shorts = list(results)
    shorts.sort(key=lambda x: x["index"])

    done_steps.extend(["cut", "reframe", "render"])

    skip_download = options.get("skip_download", False)
    if not skip_download and settings.delete_source_after_processing:
        # Delete only THIS job's source ({job_id}.*). The shared {url_hash} download cache is
        # intentionally kept (a concurrent same-URL job may be reading it); age-based
        # cleanup_files GCs it later.
        if video_path.exists():
            video_path.unlink(missing_ok=True)
            logger.info(f"[{job_id}] Source video deleted: {video_path}")

    # === Публикация (если запрошена) ===
    publish_targets = options.get("publish_targets") or []
    if publish_targets:
        username = options.get("username", "")
        update_job_state(
            job_id,
            "publishing",
            95,
            "Публикация шортсов...",
            steps=_build_steps("publish", "Загрузка...", done_steps, steps),
            shorts=shorts,
        )

        from services.publisher import TikTokPublisher, YouTubePublisher
        from services.token_encryption import decrypt_tokens

        publishers = {}
        for target in publish_targets:
            raw = _redis.get(f"oauth:{username}:{target}")
            if not raw:
                logger.warning(f"[{job_id}] Нет токена для {target}, пропуск")
                continue
            token_data = decrypt_tokens(raw.decode())
            if target == "youtube":
                publishers["youtube"] = (YouTubePublisher(), token_data)
            elif target == "tiktok":
                publishers["tiktok"] = (TikTokPublisher(), token_data)

        for i, short in enumerate(shorts):
            final_path = job_output_dir / short["filename"]
            published = {}
            for target, (pub, tokens) in publishers.items():
                try:
                    pub_url = await pub.upload(
                        tokens,
                        final_path,
                        title=short["title"],
                        description=short.get("description", ""),
                    )
                    published[target] = pub_url
                    logger.info(f"[{job_id}] Опубликован {target}: {pub_url}")
                except Exception as pub_err:
                    logger.error(f"[{job_id}] Ошибка публикации {target}: {pub_err}")
                    published[target] = f"error: {pub_err}"

            shorts[i]["published"] = published

        done_steps.append("publish")

    return shorts


def _safe_filename(text: str) -> str:
    safe = re.sub(r"[^\w\s-]", "", text.lower())
    safe = re.sub(r"[-\s]+", "-", safe).strip("-")
    return safe[:50] or "short"
