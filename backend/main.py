import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote

import redis as redis_lib
from auth import get_current_user
from config import settings
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from models.schemas import (
    BatchResponse,
    CreateBatchRequest,
    CreateJobRequest,
    CreateLocalBatchRequest,
    JobResponse,
    LocalVideoInfo,
    StopResponse,
)
from routers.auth import router as auth_router
from routers.posts import router as posts_router
from routers.presets import router as presets_router
from services.footage_library import FootageLibrary
from services.jobs import JobService
from services.storage import StorageBackendError, storage
from starlette.background import BackgroundTask
from utils.helpers import VIDEO_EXTENSIONS, content_disposition, resolve_under_root
from utils.ratelimit import rate_limit
from worker import RUMBLE_BLOCKED_MSG, celery_app

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="StreamCut API",
    description="API для нарезки длинных видео на шортсы, генерации постов, отслеживания задач, пресетов и подключений к платформам публикации.",
    version="1.0.0",
    openapi_tags=[
        {"name": "Проверка", "description": "Проверка состояния сервиса и быстрые операционные метрики."},
        {"name": "Авторизация", "description": "Регистрация, вход и профиль текущего пользователя."},
        {"name": "Задачи", "description": "Задачи обработки видео, статусы и готовые файлы."},
        {"name": "Пакетная обработка", "description": "Пакетная обработка нескольких видео."},
        {"name": "Посты", "description": "Сохранённые коллекции AI-постов для соцсетей."},
        {"name": "Пресеты", "description": "Пользовательские пресеты настроек обработки."},
        {"name": "Футажи", "description": "Категории подготовленных B-roll футажей."},
        {
            "name": "Локальная папка",
            "description": "Обработка видеофайлов из примонтированной локальной папки без скачивания.",
        },
        {"name": "Видео", "description": "Получение информации об исходном видео."},
    ],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/auth", tags=["Авторизация"])
app.include_router(posts_router, prefix="/posts", tags=["Посты"])
app.include_router(presets_router, prefix="/presets", tags=["Пресеты"])

app.mount(
    "/storage",
    StaticFiles(directory=str(settings.processed_path)),
    name="storage",
)

redis_client = redis_lib.from_url(settings.redis_url)
job_service = JobService(redis_client, celery_app)

_video_rate_limit = rate_limit(settings.rate_limit_video_info_per_minute, "video")


@app.get(
    "/health",
    tags=["Проверка"],
    summary="Проверить состояние сервиса",
    description="Проверяет доступность backend и Redis. Возвращает статус сервиса и версию API.",
)
async def health():
    redis_client.ping()
    return {"status": "ok", "version": "1.0.0"}


@app.get(
    "/files/{key:path}",
    tags=["Задачи"],
    summary="Скачать готовый шортс",
    description=(
        "Стримит файл из MinIO (или локального хранилища) через backend. "
        "Доступен только префикс `processed/` — footage_library, cache, downloads не отдаются."
    ),
)
def get_file(key: str, _: str = Depends(get_current_user)):
    # auth dep is soft-fail-to-"guest" today (matches other endpoints).
    # Kept as the hook point for future per-user authorization; not a real boundary now.
    key = unquote(key).lstrip("/")
    if not key.startswith("processed/") or ".." in key.split("/"):
        raise HTTPException(status_code=400, detail="Invalid key")

    filename = key.rsplit("/", 1)[-1]
    media_type = "video/mp4" if filename.lower().endswith(".mp4") else "application/octet-stream"

    if storage.enabled:
        try:
            obj = storage.stream(key)
        except StorageBackendError as exc:
            raise HTTPException(status_code=503, detail="Storage backend unavailable") from exc
        if obj is None:
            raise HTTPException(status_code=404, detail=f"File not found: {key}")
        return StreamingResponse(
            obj["Body"].iter_chunks(chunk_size=65536),
            media_type=media_type,
            headers={
                # RFC 5987 — a raw Cyrillic filename here is not latin-1 encodable and 500s.
                "Content-Disposition": content_disposition(filename),
                "Content-Length": str(obj["ContentLength"]),
            },
        )

    try:
        local_path = resolve_under_root(settings.processed_path, key.removeprefix("processed/"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid key") from exc
    if not local_path.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {key}")
    return FileResponse(local_path, media_type=media_type, filename=filename)


@app.get(
    "/footage/categories",
    tags=["Футажи"],
    summary="Получить категории футажей",
    description="Возвращает список доступных категорий B-roll футажей из подготовленной библиотеки.",
)
async def footage_categories():
    """Return the list of available footage categories from the prepared library."""
    lib = FootageLibrary(settings.footage_library_path).load()
    return {"categories": lib.list_categories()}


@app.get(
    "/local-roots",
    tags=["Локальная папка"],
    summary="Получить корни локальных папок",
    description="Возвращает примонтированные корни для входных файлов и output-нарезок, а также признак записи.",
)
async def list_local_roots(_: str = Depends(get_current_user)):
    return {
        "input_root": str(settings.local_videos_path),
        "input_root_writable": False,
        "output_root": str(settings.local_output_path),
        "output_root_writable": settings.local_output_path.exists() and os.access(settings.local_output_path, os.W_OK),
    }


@app.get(
    "/local-folders",
    tags=["Локальная папка"],
    summary="Просмотреть подпапки локального корня",
    description="Возвращает список подпапок одного уровня внутри input или output корня (опционально с subpath).",
)
async def list_local_folders(root: str = "input", subpath: str = "", _: str = Depends(get_current_user)):
    if root not in ("input", "output"):
        raise HTTPException(status_code=400, detail="root must be 'input' or 'output'")
    root_path = settings.local_videos_path if root == "input" else settings.local_output_path
    if not root_path.exists():
        return {
            "subpath": subpath,
            "folders": [],
            "error": f"Корень {root_path} не существует (volume не примонтирован)",
        }
    try:
        target = resolve_under_root(root_path, subpath)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Папка не найдена: {subpath}")
    folders = []
    try:
        for entry in target.iterdir():
            if entry.is_dir():
                folders.append(entry.name)
    except PermissionError as e:
        raise HTTPException(status_code=500, detail=f"Нет доступа: {e}") from e
    folders.sort()
    return {"subpath": subpath, "folders": folders}


@app.get(
    "/local-videos",
    response_model=list[LocalVideoInfo],
    tags=["Локальная папка"],
    summary="Список видеофайлов в локальной папке",
    description="Возвращает видеофайлы из input-корня (опционально внутри subpath). Пропускает файлы, изменённые менее 5 секунд назад.",
)
async def list_local_videos(subpath: str = "", _: str = Depends(get_current_user)):
    root = settings.local_videos_path
    if not root.exists():
        return []
    if not os.access(root, os.R_OK):
        raise HTTPException(
            status_code=500,
            detail=(
                f"Папка {root} существует, но недоступна для чтения процессом backend. "
                "Проверь права доступа (UID контейнера vs владелец папки на хосте)."
            ),
        )

    try:
        target = resolve_under_root(root, subpath)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if not target.is_dir():
        raise HTTPException(status_code=404, detail=f"Папка не найдена: {subpath}")

    cutoff = time.time() - 5  # skip files still being written
    items: list[LocalVideoInfo] = []
    for entry in target.iterdir():
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        stat = entry.stat()
        if stat.st_mtime > cutoff:
            continue
        rel = entry.relative_to(root.resolve()).as_posix()
        items.append(
            LocalVideoInfo(
                filename=rel,
                size_bytes=stat.st_size,
                modified_at=datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat(),
            )
        )
    items.sort(key=lambda i: i.modified_at, reverse=True)
    return items


@app.post(
    "/jobs/local-batch",
    response_model=BatchResponse,
    tags=["Локальная папка"],
    summary="Создать батч задач из локальной папки",
    description="Создаёт пакет задач обработки из выбранных файлов в примонтированной локальной папке. Задачи обрабатываются последовательно.",
)
async def create_local_batch(request: CreateLocalBatchRequest, username: str = Depends(get_current_user)):
    response = job_service.create_local_batch(request, username)
    logger.info(
        "local_batch_created batch_id=%s files=%s username=%s",
        response.batch_id,
        response.total,
        username,
    )
    return response


@app.get(
    "/jobs/active-count",
    tags=["Проверка"],
    summary="Посчитать активные задачи",
    description="Возвращает количество задач, которые ещё не завершены и не упали с ошибкой.",
)
async def active_jobs_count():
    """Public endpoint for dashboard health monitoring (no auth required)."""
    return {"count": job_service.count_active_jobs()}


@app.post(
    "/jobs",
    response_model=JobResponse,
    tags=["Задачи"],
    summary="Создать задачу обработки",
    description="Создаёт задачу обработки одного видео по ссылке. Требует авторизацию Bearer token.",
)
async def create_job(request: CreateJobRequest, username: str = Depends(get_current_user)):
    response = job_service.create_job(request, username)
    logger.info("job_created job_id=%s username=%s url=%s", response.job_id, username, request.url)
    return response


@app.post(
    "/batch",
    response_model=BatchResponse,
    tags=["Пакетная обработка"],
    summary="Создать пакет задач",
    description="Создаёт несколько задач обработки из списка ссылок. Требует авторизацию Bearer token.",
)
async def create_batch(request: CreateBatchRequest, username: str = Depends(get_current_user)):
    response = job_service.create_batch(request, username)
    logger.info("batch_created batch_id=%s jobs=%s username=%s", response.batch_id, response.total, username)
    return response


@app.get(
    "/batch/{batch_id}",
    tags=["Пакетная обработка"],
    summary="Получить статус пакета",
    description="Возвращает задачи внутри пакета, их статусы и количество завершённых обработок.",
)
async def get_batch(batch_id: str, username: str = Depends(get_current_user)):
    return job_service.get_batch(batch_id, username)


@app.post(
    "/batch/{batch_id}/stop",
    response_model=StopResponse,
    tags=["Пакетная обработка"],
    summary="Остановить пакет задач",
    description="Останавливает все незавершённые задачи пакета. Требует авторизацию Bearer token.",
)
async def stop_batch(batch_id: str, username: str = Depends(get_current_user)):
    job_service.ensure_batch_owner(batch_id, username)
    response = job_service.stop_batch(batch_id, username)
    logger.info(
        "batch_stopped batch_id=%s stopped=%s already_terminal=%s username=%s",
        batch_id,
        len(response.stopped),
        len(response.already_terminal),
        username,
    )
    return response


@app.get(
    "/jobs",
    response_model=list[JobResponse],
    tags=["Задачи"],
    summary="Получить список задач",
    description="Возвращает задачи текущего пользователя по Bearer token. Без токена используются гостевые задачи.",
)
async def list_jobs(username: str = Depends(get_current_user)):
    return job_service.list_user_jobs(username)


@app.post(
    "/jobs/{job_id}/stop",
    response_model=StopResponse,
    tags=["Задачи"],
    summary="Остановить задачу",
    description="Останавливает незавершённую задачу обработки. Требует авторизацию Bearer token.",
)
async def stop_job(job_id: str, username: str = Depends(get_current_user)):
    job_service.ensure_job_owner(job_id, username)
    response = job_service.stop_job(job_id, username)
    logger.info(
        "job_stopped job_id=%s stopped=%s username=%s",
        job_id,
        len(response.stopped),
        username,
    )
    return response


@app.get(
    "/jobs/{job_id}",
    response_model=JobResponse,
    tags=["Задачи"],
    summary="Получить статус задачи",
    description="Возвращает статус, прогресс, шаги обработки, готовые шортсы, посты и детали ошибки по задаче.",
)
async def get_job(job_id: str, username: str = Depends(get_current_user)):
    return job_service.get_job(job_id, username)


_TYPE_EMOJIS = {
    "meaningful": "🧵",
    "trigger": "🔥",
    "bite": "💥",
}

_PLATFORM_LABELS = {
    "threads": "Threads",
    "x": "X / Twitter",
}


@app.get(
    "/jobs/{job_id}/posts-txt",
    tags=["Задачи"],
    summary="Скачать посты задачи TXT",
    description="Скачивает сгенерированные посты для задачи в виде текстового файла.",
)
async def download_posts_txt(job_id: str, footer: str = "", username: str = Depends(get_current_user)):
    job_service.ensure_job_owner(job_id, username)
    data = job_service.get_job_state(job_id)
    posts = data.get("posts")
    if not posts:
        raise HTTPException(status_code=404, detail="Посты не найдены")

    lines = []
    for i, post in enumerate(posts, 1):
        post_type = post.get("type", "")
        platform = post.get("platform", "")
        hook = post.get("hook")
        body = post.get("body")
        content = post.get("content", "")

        emoji = _TYPE_EMOJIS.get(post_type, "📝")
        platform_label = _PLATFORM_LABELS.get(platform, platform)

        lines.append(f"{emoji} Пост #{i} — {platform_label}")
        lines.append("-" * 30)

        if hook:
            lines.append("🔥 HOOK:")
            lines.append(hook)
            lines.append("")

        if body:
            lines.append("📝 BODY:")
            lines.append(body)
            lines.append("")

        if not hook and not body and content:
            lines.append(content)
            lines.append("")

        if footer:
            lines.append(footer)
            lines.append("")

        lines.append("")

    text = "\n".join(lines)
    return PlainTextResponse(
        text,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": content_disposition(f"posts-{job_id}.txt")},
    )


def _short_description_block(short: dict) -> str:
    """Render one short's title/description as the text block used in descriptions.txt
    and in the single-short ZIP's <stem>.txt."""
    title = short.get("title") or ""
    description = short.get("description") or ""
    return f"Заголовок: {title}\nОписание: {description}\n"


def _get_job_shorts(job_id: str) -> list[dict]:
    """Job's shorts list, or [] if the job state is missing/has none — never raises."""
    try:
        state = job_service.get_job_state(job_id)
    except HTTPException:
        return []
    return state.get("shorts") or []


def _zip_streaming_response(tmp, filename: str) -> StreamingResponse:
    """Stream an already-written ZIP temp file back in 1 MiB chunks instead of returning it
    as a BytesIO. Starlette iterates a bytes-like response body LINE BY LINE (split on
    b"\\n"), so a large binary zip served straight from a BytesIO turns into hundreds of
    thousands of tiny chunks — each one a thread-pool hop, seconds of CPU per download — on
    top of holding the whole archive in memory. ``tmp`` must already contain the finished
    zip (position doesn't matter, this seeks). It is closed by a background task, which
    Starlette runs after the response on completion AND on client disconnect — the
    generator's ``finally`` alone only runs at GC time after a disconnect, keeping the
    unlinked temp file (up to the full ZIP size) on disk until then."""
    size = tmp.seek(0, 2)  # 2 = SEEK_END
    tmp.seek(0)

    def _iter_chunks():
        try:
            while True:
                chunk = tmp.read(1024 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            tmp.close()

    return StreamingResponse(
        _iter_chunks(),
        media_type="application/zip",
        headers={
            "Content-Disposition": content_disposition(filename),
            "Content-Length": str(size),
        },
        background=BackgroundTask(tmp.close),
    )


@app.get(
    "/jobs/{job_id}/zip",
    tags=["Задачи"],
    summary="Скачать клипы ZIP",
    description="Скачивает все готовые MP4-клипы задачи одним ZIP-архивом.",
)
def download_zip(job_id: str, username: str = Depends(get_current_user)):
    job_service.ensure_job_owner(job_id, username)

    import tempfile
    import zipfile

    job_dir, minio_prefix = job_service.get_job_storage_paths(job_id)
    tmp = tempfile.TemporaryFile()
    found = False

    shorts = _get_job_shorts(job_id)
    descriptions_txt = None
    if shorts:
        parts = []
        for short in sorted(shorts, key=lambda s: s.get("index", 0)):
            parts.append(f"{short.get('index')}. {short.get('filename', '')}\n")
            parts.append(_short_description_block(short))
            parts.append("\n")
        descriptions_txt = "".join(parts)

    # Try local files first (covers custom output_root from /jobs/local-batch)
    if job_dir.exists():
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zf:
            for f in job_dir.iterdir():
                if f.is_file() and f.suffix == ".mp4":
                    zf.write(f, f.name)  # streams straight from disk, no in-memory copy
                    found = True
            if found and descriptions_txt:
                zf.writestr("descriptions.txt", descriptions_txt)

    # Fall back to MinIO using the same folder_name as worker uploaded under
    if not found and storage.enabled:
        keys = storage.list_keys(minio_prefix)
        mp4_keys = [k for k in keys if k.endswith(".mp4")]
        if mp4_keys:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zf:
                for key in mp4_keys:
                    data = storage.download_bytes(key)
                    if data:
                        filename = key.rsplit("/", 1)[-1]
                        zf.writestr(filename, data)
                        found = True
                if found and descriptions_txt:
                    zf.writestr("descriptions.txt", descriptions_txt)

    if not found:
        tmp.close()
        raise HTTPException(status_code=404, detail="Файлы не найдены")

    return _zip_streaming_response(tmp, f"shorts-{job_id[:8]}.zip")


@app.get(
    "/jobs/{job_id}/shorts/{index}/zip",
    tags=["Задачи"],
    summary="Скачать один клип ZIP",
    description="Скачивает один готовый MP4-клип вместе с его заголовком и описанием одним ZIP-архивом.",
)
def download_short_zip(job_id: str, index: int, username: str = Depends(get_current_user)):
    job_service.ensure_job_owner(job_id, username)

    import re
    import tempfile
    import zipfile

    shorts = _get_job_shorts(job_id)
    short = next((s for s in shorts if s.get("index") == index), None)
    if short is None:
        raise HTTPException(status_code=404, detail="Клип не найден")

    # filename comes from Redis state. Path(...).name strips "/"-separated directory
    # components, but NOT "\\" (not a separator on POSIX, where this runs — a filename can
    # legally contain a literal backslash) and does NOT collapse a bare ".."/"." (e.g.
    # PurePosixPath("..").name == ".."). So the real guard is the pattern below: every
    # filename the worker can produce is exactly worker._safe_filename's output (word chars,
    # which includes Cyrillic, plus "-") sandwiched in "short_{n}_{...}.mp4" — nothing outside
    # [\w.-]+\.mp4 is ever a real clip, which also rules out "..", ".", and any separator.
    filename = Path(short.get("filename") or "").name
    if not re.fullmatch(r"[\w.-]+\.mp4", filename):
        raise HTTPException(status_code=404, detail="Файл не найден")

    job_dir, minio_prefix = job_service.get_job_storage_paths(job_id)
    local_path = job_dir / filename

    minio_data = None
    if not local_path.is_file():
        if storage.enabled:
            minio_data = storage.download_bytes(f"{minio_prefix}{filename}")
        if not minio_data:
            raise HTTPException(status_code=404, detail="Файл не найден")

    stem = Path(filename).stem or "short"
    tmp = tempfile.TemporaryFile()
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zf:
        if minio_data is not None:
            zf.writestr(filename, minio_data)
        else:
            zf.write(local_path, filename)  # streams straight from disk, no in-memory copy
        zf.writestr(f"{stem}.txt", _short_description_block(short))

    return _zip_streaming_response(tmp, f"{stem}.zip")


@app.delete(
    "/jobs/{job_id}",
    tags=["Задачи"],
    summary="Удалить задачу",
    description="Удаляет состояние задачи и сгенерированные файлы из локального или S3-совместимого хранилища.",
)
def delete_job(job_id: str, username: str = Depends(get_current_user)):
    job_service.ensure_job_owner(job_id, username)

    job_dir, minio_prefix = job_service.get_job_storage_paths(job_id)

    if job_dir.exists():
        import shutil

        shutil.rmtree(job_dir)

    if storage.enabled:
        storage.delete_prefix(minio_prefix)

    redis_client.delete(f"job:{job_id}:state")
    redis_client.delete(f"job:{job_id}:owner")
    redis_client.srem("jobs:active", job_id)
    redis_client.srem(f"user_jobs:{username}", job_id)
    return {"message": "Задача удалена"}


@app.get("/download-video", include_in_schema=False, dependencies=[Depends(_video_rate_limit)])
async def download_video(url: str):
    """Скачивает видео через yt-dlp и отдаёт файл пользователю."""
    import hashlib

    from fastapi.responses import FileResponse
    from services.downloader import RumbleBlockedError, VideoDownloader

    downloader = VideoDownloader(settings.temp_path)
    file_id = hashlib.md5(url.encode()).hexdigest()[:12]

    try:
        info = await downloader.get_video_info(url)
        title = info.get("title", "video") or "video"
        # Безопасное имя файла
        safe_title = "".join(c for c in title if c.isalnum() or c in " _-").strip()[:80] or "video"

        video_path, _ = await downloader.download(url=url, job_id=f"dl_{file_id}", max_duration=0)

        return FileResponse(
            path=str(video_path),
            filename=f"{safe_title}.mp4",
            media_type="video/mp4",
            background=None,
        )
    except RumbleBlockedError:
        raise HTTPException(status_code=422, detail=RUMBLE_BLOCKED_MSG) from None
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from None


@app.get(
    "/video-info",
    tags=["Видео"],
    summary="Получить информацию о видео",
    description="Через yt-dlp получает название, длительность, превью и автора исходного видео по ссылке.",
    dependencies=[Depends(_video_rate_limit)],
)
async def get_video_info(url: str):
    from services.downloader import RumbleBlockedError, VideoDownloader

    downloader = VideoDownloader(settings.downloads_path)
    try:
        info = await downloader.get_video_info(url)
        return {
            "title": info.get("title"),
            "duration": info.get("duration"),
            "thumbnail": info.get("thumbnail"),
            "uploader": info.get("uploader"),
        }
    except RumbleBlockedError:
        raise HTTPException(status_code=422, detail=RUMBLE_BLOCKED_MSG) from None
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
