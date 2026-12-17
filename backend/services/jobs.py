import hashlib
import json
import os
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from config import settings
from fastapi import HTTPException
from models.schemas import (
    BatchResponse,
    CreateBatchRequest,
    CreateJobRequest,
    CreateLocalBatchRequest,
    JobResponse,
    JobStatus,
    StopResponse,
)
from redis import Redis
from utils.helpers import VIDEO_EXTENSIONS, resolve_under_root, safe_filename

JOB_STATE_TTL_SECONDS = settings.job_state_ttl_seconds
BATCH_TTL_SECONDS = settings.batch_ttl_seconds

# Redis index sets — avoid O(all-jobs) scan_iter on every /jobs and /jobs/active-count call.
ACTIVE_JOBS_KEY = "jobs:active"  # non-terminal job ids; SREM'd by worker.update_job_state on done/error

TERMINAL_STATUSES = ("done", "error")


def _user_jobs_key(username: str) -> str:
    return f"user_jobs:{username}"


def _decode(value: bytes | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return value


def _request_options(request: CreateJobRequest | CreateBatchRequest, username: str) -> dict[str, Any]:
    return {
        "language": request.language,
        "max_shorts": request.max_shorts,
        "min_duration": request.min_duration,
        "max_duration": request.max_duration,
        "caption_style": request.caption_style,
        "reframe_mode": request.reframe_mode,
        "add_music": request.add_music,
        "footage_layout": request.footage_layout,
        "footage_category": request.footage_category,
        "caption_position": request.caption_position,
        "add_watermark": request.add_watermark,
        "publish_targets": request.publish_targets,
        "output_mode": request.output_mode,
        "post_footer": request.post_footer,
        "username": username,
    }


def _job_response(job_id: str, data: dict[str, Any]) -> JobResponse:
    return JobResponse(
        job_id=job_id,
        status=JobStatus(data.get("status", "pending")),
        message=data.get("message", ""),
        progress=data.get("progress", 0),
        steps=data.get("steps"),
        shorts=data.get("shorts"),
        posts=data.get("posts"),
        error=data.get("error"),
        video_title=data.get("video_title"),
        post_collection_id=data.get("post_collection_id"),
    )


class JobService:
    def __init__(self, redis_client: Redis, celery_app: Any):
        self.redis = redis_client
        self.celery_app = celery_app

    def _index_job(self, job_id: str, username: str) -> None:
        """Register a new job in the per-user and global active-job index sets."""
        self.redis.sadd(_user_jobs_key(username), job_id)
        self.redis.sadd(ACTIVE_JOBS_KEY, job_id)

    def _rollback_unqueued_job(self, job_id: str, username: str, batch_id: str | None = None) -> None:
        """Remove Redis state/index entries if broker enqueue fails so no zombie pending job leaks."""
        self.redis.srem(ACTIVE_JOBS_KEY, job_id)
        self.redis.srem(_user_jobs_key(username), job_id)
        if batch_id:
            self.redis.srem(f"batch:{batch_id}", job_id)
            self.redis.delete(f"job:{job_id}:batch")
        self.redis.delete(f"job:{job_id}:state", f"job:{job_id}:owner")

    def count_user_active_jobs(self, username: str) -> int:
        job_ids = self._decode_many(self.redis.smembers(_user_jobs_key(username)))
        if not job_ids:
            return 0
        states = self.redis.mget([f"job:{jid}:state" for jid in job_ids])
        active = 0
        for raw in states:
            if not raw:
                continue
            try:
                if json.loads(raw).get("status") not in ("done", "error"):
                    active += 1
            except (json.JSONDecodeError, TypeError):
                pass
        return active

    def check_admission(self, username: str, incoming: int = 1) -> None:
        """Backpressure: reject submissions that would overload the shared GPU box (HTTP 429)."""
        if self.count_active_jobs() + incoming > settings.request_max_active_jobs:
            raise HTTPException(status_code=429, detail="Сервис занят обработкой, попробуйте через минуту")
        if self.count_user_active_jobs(username) + incoming > settings.request_max_active_jobs_per_user:
            raise HTTPException(
                status_code=429,
                detail=f"Слишком много активных задач (лимит {settings.request_max_active_jobs_per_user}), дождитесь завершения",
            )

    def ensure_job_owner(self, job_id: str, username: str) -> None:
        owner = _decode(self.redis.get(f"job:{job_id}:owner"))
        if owner and owner != username:
            raise HTTPException(status_code=403, detail="Нет доступа")

    def ensure_batch_owner(self, batch_id: str, username: str) -> None:
        owner = _decode(self.redis.get(f"batch:{batch_id}:owner"))
        if owner and owner != username:
            raise HTTPException(status_code=403, detail="Нет доступа")

    # ── Stop ─────────────────────────────────────────────────────────────

    def _job_status(self, job_id: str) -> str | None:
        raw = self.redis.get(f"job:{job_id}:state")
        if not raw:
            return None
        try:
            return json.loads(raw).get("status")
        except (json.JSONDecodeError, TypeError):
            return None

    def _stop_one(self, job_id: str, username: str) -> bool:
        """Stop a single job. Returns True iff it was non-terminal (and thus actually stopped).

        Terminal jobs are left untouched (no revoke, no state mutation). Artifacts in
        MinIO/local stay intact; only owner mapping is preserved for later access.
        """
        from worker import _release_batch_slot

        from services.gpu_gate import release_gpu_slots

        status = self._job_status(job_id)
        if status in TERMINAL_STATUSES:
            return False

        # (a) Sticky sentinel FIRST — before revoke — so an acks_late redelivery or a
        # task.retry requeue of this job short-circuits in the worker's stop guard.
        self.redis.setex(f"job:{job_id}:stopped", JOB_STATE_TTL_SECONDS, "1")

        # (b) Revoke the running/queued Celery task (job_id == task_id).
        try:
            self.celery_app.control.revoke(job_id, terminate=True, signal="SIGTERM")
        except Exception:
            pass

        # (c) Free any held slots (idempotent).
        _release_batch_slot(job_id)
        release_gpu_slots(job_id)

        # (d) Drop from the global active set.
        self.redis.srem(ACTIVE_JOBS_KEY, job_id)

        # (e) Overwrite state to a terminal "stopped" error and drop from the user index.
        payload = {
            "status": "error",
            "progress": 0,
            "message": "Остановлено пользователем",
            "error": "stopped",
        }
        self.redis.setex(f"job:{job_id}:state", JOB_STATE_TTL_SECONDS, json.dumps(payload, ensure_ascii=False))
        self.redis.srem(_user_jobs_key(username), job_id)
        return True

    def stop_job(self, job_id: str, username: str) -> StopResponse:
        self.ensure_job_owner(job_id, username)
        stopped = self._stop_one(job_id, username)
        if stopped:
            return StopResponse(stopped=[job_id], already_terminal=[], total=1)
        return StopResponse(stopped=[], already_terminal=[job_id], total=1)

    def stop_batch(self, batch_id: str, username: str) -> StopResponse:
        from worker import celery_app  # noqa: F401  (ensure worker import side-effects loaded lazily)

        self.ensure_batch_owner(batch_id, username)
        job_ids = self._decode_many(self.redis.smembers(f"batch:{batch_id}"))
        if not job_ids:
            # Empty/expired batch is idempotent — no 404.
            return StopResponse(stopped=[], already_terminal=[], total=0)

        non_terminal = [jid for jid in job_ids if self._job_status(jid) not in TERMINAL_STATUSES]
        # Bulk-revoke non-terminal jobs up front (cheaper than per-job control round-trips).
        if non_terminal:
            try:
                self.celery_app.control.revoke(non_terminal, terminate=True, signal="SIGTERM")
            except Exception:
                pass

        stopped: list[str] = []
        already_terminal: list[str] = []
        for jid in job_ids:
            if self._stop_one(jid, username):
                stopped.append(jid)
            else:
                already_terminal.append(jid)
        return StopResponse(stopped=stopped, already_terminal=already_terminal, total=len(job_ids))

    def create_job(self, request: CreateJobRequest, username: str) -> JobResponse:
        self.check_admission(username, incoming=1)
        job_id = str(uuid.uuid4())
        options = _request_options(request, username)
        options["srt_timecodes"] = request.srt_timecodes

        self.set_job_state(job_id, "pending", 0, "Задача создана, ожидает обработки")
        self.redis.set(f"job:{job_id}:owner", username)
        self._index_job(job_id, username)
        try:
            self.enqueue_process_video(job_id, request.url, options)
        except Exception:
            self._rollback_unqueued_job(job_id, username)
            raise

        return JobResponse(
            job_id=job_id,
            status=JobStatus.PENDING,
            message="Задача создана",
            progress=0,
            video_title=None,
            post_collection_id=None,
        )

    def create_batch(self, request: CreateBatchRequest, username: str) -> BatchResponse:
        self.check_admission(username, incoming=len(request.urls))
        batch_id = str(uuid.uuid4())
        options = _request_options(request, username)
        jobs = []

        for url in request.urls:
            job_id = str(uuid.uuid4())
            self.set_job_state(job_id, "pending", 0, "В очереди")
            self.redis.set(f"job:{job_id}:owner", username)
            self._index_job(job_id, username)
            self.redis.sadd(f"batch:{batch_id}", job_id)
            self.redis.setex(f"job:{job_id}:batch", BATCH_TTL_SECONDS, batch_id)
            try:
                self.enqueue_process_video(job_id, url, options)
            except Exception:
                self._rollback_unqueued_job(job_id, username, batch_id=batch_id)
                raise

            jobs.append(
                JobResponse(
                    job_id=job_id,
                    status=JobStatus.PENDING,
                    message=f"В очереди: {url[:60]}",
                    progress=0,
                    video_title=None,
                    post_collection_id=None,
                )
            )

        self.redis.setex(f"batch:{batch_id}:owner", BATCH_TTL_SECONDS, username)
        return BatchResponse(batch_id=batch_id, jobs=jobs, total=len(jobs))

    def create_local_batch(self, request: CreateLocalBatchRequest, username: str) -> BatchResponse:
        input_root = settings.local_videos_path.resolve()
        if not input_root.exists():
            raise HTTPException(
                status_code=400,
                detail=f"Корень источников не существует: {input_root}. Проверь LOCAL_VIDEO_DIR в .env.",
            )

        try:
            source_base = resolve_under_root(input_root, request.source_dir)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not source_base.is_dir():
            raise HTTPException(status_code=400, detail=f"Папка-источник не найдена: {request.source_dir or '/'}")

        output_root: Path
        if request.output_dir is not None:
            output_root_base = settings.local_output_path.resolve()
            if not output_root_base.exists():
                raise HTTPException(
                    status_code=400,
                    detail=f"Корень output не существует: {output_root_base}. Проверь LOCAL_OUTPUT_DIR в .env.",
                )
            try:
                output_root = resolve_under_root(output_root_base, request.output_dir)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            output_root.mkdir(parents=True, exist_ok=True)
            if not os.access(output_root, os.W_OK):
                raise HTTPException(
                    status_code=500,
                    detail=f"Папка для нарезок недоступна для записи: {output_root}",
                )
        else:
            output_root = settings.processed_path.resolve()

        resolved: list[tuple[str, Path]] = []
        for raw_name in request.filenames:
            if not raw_name:
                raise HTTPException(status_code=400, detail="Пустое имя файла")
            candidate = (source_base / raw_name.replace("\\", "/")).resolve()
            if not candidate.is_relative_to(input_root):
                raise HTTPException(status_code=400, detail=f"Путь выходит за пределы корня: {raw_name!r}")
            if not candidate.is_file():
                raise HTTPException(status_code=404, detail=f"Файл не найден: {raw_name}")
            if candidate.suffix.lower() not in VIDEO_EXTENSIONS:
                raise HTTPException(status_code=400, detail=f"Неподдерживаемое расширение: {raw_name}")
            resolved.append((raw_name, candidate))

        used_folder_names: set[str] = set()
        file_plan: list[tuple[str, Path, str]] = []
        for raw_name, path in resolved:
            base = safe_filename(path.stem)
            folder = base
            if folder in used_folder_names:
                suffix = hashlib.md5(raw_name.encode("utf-8")).hexdigest()[:4]
                folder = f"{base}_{suffix}"
            used_folder_names.add(folder)
            file_plan.append((raw_name, path, folder))

        batch_id = str(uuid.uuid4())

        base_options = {
            "language": request.language,
            "max_shorts": request.max_shorts,
            "min_duration": request.min_duration,
            "max_duration": request.max_duration,
            "caption_style": request.caption_style,
            "reframe_mode": request.reframe_mode,
            "add_music": request.add_music,
            "footage_layout": request.footage_layout,
            "footage_category": request.footage_category,
            "caption_position": request.caption_position,
            "add_watermark": request.add_watermark,
            "output_mode": request.output_mode,
            "post_footer": request.post_footer,
            "username": username,
            "skip_download": True,
            "local_batch_id": batch_id,
            "output_root": str(output_root),
        }

        self.check_admission(username, incoming=len(file_plan))
        jobs = []
        for raw_name, path, folder in file_plan:
            job_id = str(uuid.uuid4())
            self.set_job_state(job_id, "pending", 0, f"В очереди локального батча: {raw_name}")
            self.redis.set(f"job:{job_id}:owner", username)
            self._index_job(job_id, username)
            self.redis.sadd(f"batch:{batch_id}", job_id)
            self.redis.setex(f"job:{job_id}:batch", BATCH_TTL_SECONDS, batch_id)

            options = {
                **base_options,
                "video_path": str(path),
                "output_folder_name": folder,
                "source_filename": raw_name,
            }
            try:
                self.enqueue_process_video(job_id, str(path), options)
            except Exception:
                self._rollback_unqueued_job(job_id, username, batch_id=batch_id)
                raise

            jobs.append(
                JobResponse(
                    job_id=job_id,
                    status=JobStatus.PENDING,
                    message=f"В очереди: {raw_name}",
                    progress=0,
                    video_title=raw_name,
                    post_collection_id=None,
                )
            )

        self.redis.setex(f"batch:{batch_id}:owner", BATCH_TTL_SECONDS, username)
        return BatchResponse(batch_id=batch_id, jobs=jobs, total=len(jobs))

    def enqueue_process_video(self, job_id: str, url: str, options: dict[str, Any]) -> None:
        self.celery_app.send_task("process_video", args=[job_id, url, options], task_id=job_id)

    def set_job_state(self, job_id: str, status: str, progress: int, message: str) -> None:
        payload = {
            "status": status,
            "progress": progress,
            "message": message,
        }
        self.redis.setex(f"job:{job_id}:state", JOB_STATE_TTL_SECONDS, json.dumps(payload, ensure_ascii=False))

    def get_job(self, job_id: str, username: str) -> JobResponse:
        self.ensure_job_owner(job_id, username)
        data = self.get_job_state(job_id)
        return _job_response(job_id, data)

    def get_job_state(self, job_id: str) -> dict[str, Any]:
        raw = self.redis.get(f"job:{job_id}:state")
        if not raw:
            raise HTTPException(status_code=404, detail="Задача не найдена")
        return json.loads(raw)

    def get_job_storage_paths(self, job_id: str) -> tuple[Path, str]:
        """Return (local_dir, minio_prefix) for a job's output, honoring custom
        output_folder_name and output_root persisted in Redis state by worker.

        Falls back to (settings.processed_path / job_id, f"processed/{job_id}/")
        when state is missing, corrupt, or contains untrusted values (defense
        in depth — current writers sanitize, but Redis is shared mutable state).
        Single-URL jobs without a custom folder also hit this fallback.

        NOTE: Callers MUST call ensure_job_owner(job_id, username) first; this
        helper does not check ownership.
        """
        folder_name = job_id
        output_root: Path = settings.processed_path
        raw = self.redis.get(f"job:{job_id}:state")
        if raw:
            try:
                state = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
                candidate_name = state.get("output_folder_name") or job_id
                if "/" not in candidate_name and "\\" not in candidate_name and ".." not in candidate_name.split("/"):
                    folder_name = candidate_name
                raw_root = state.get("output_root")
                if raw_root:
                    output_root = Path(raw_root)
            except json.JSONDecodeError:
                pass
        return output_root / folder_name, f"processed/{folder_name}/"

    def list_user_jobs(self, username: str) -> list[JobResponse]:
        # Read the per-user index set + one MGET, instead of scanning the whole keyspace.
        job_ids = self._decode_many(self.redis.smembers(_user_jobs_key(username)))
        if not job_ids:
            return []
        states = self.redis.mget([f"job:{jid}:state" for jid in job_ids])
        jobs = []
        stale = []
        for jid, raw in zip(job_ids, states, strict=False):
            if raw:
                jobs.append(_job_response(jid, json.loads(raw)))
            else:
                stale.append(jid)  # state TTL-expired; drop from index
        if stale:
            self.redis.srem(_user_jobs_key(username), *stale)
        return jobs

    def get_batch(self, batch_id: str, username: str) -> dict[str, Any]:
        self.ensure_batch_owner(batch_id, username)
        job_ids = self.redis.smembers(f"batch:{batch_id}")
        if not job_ids:
            raise HTTPException(status_code=404, detail="Batch не найден")

        jobs = []
        for job_id in self._decode_many(job_ids):
            raw = self.redis.get(f"job:{job_id}:state")
            if raw:
                jobs.append(_job_response(job_id, json.loads(raw)))

        completed = sum(1 for job in jobs if job.status in (JobStatus.DONE, JobStatus.ERROR))
        return {"batch_id": batch_id, "jobs": jobs, "total": len(jobs), "completed": completed}

    def count_active_jobs(self) -> int:
        # Self-healing count over the active-job set. A raw SCARD would leak: when a worker is
        # SIGKILL'd mid-job (container recreate/crash), update_job_state's SREM never runs, and
        # once the job state TTL-expires the orphan inflates this count forever — 429'ing every
        # new submission. So validate each member against its real state and prune orphans
        # (missing/terminal), mirroring list_user_jobs' stale cleanup.
        job_ids = self._decode_many(self.redis.smembers(ACTIVE_JOBS_KEY))
        if not job_ids:
            return 0
        states = self.redis.mget([f"job:{jid}:state" for jid in job_ids])
        active = 0
        stale = []
        for jid, raw in zip(job_ids, states, strict=False):
            if not raw:
                stale.append(jid)  # state TTL-expired or never written
                continue
            try:
                if json.loads(raw).get("status") in TERMINAL_STATUSES:
                    stale.append(jid)  # done/error but never SREM'd (killed before terminal write)
                else:
                    active += 1
            except (json.JSONDecodeError, TypeError):
                stale.append(jid)
        if stale:
            self.redis.srem(ACTIVE_JOBS_KEY, *stale)
        return active

    @staticmethod
    def _decode_many(values: Iterable[bytes | str]) -> list[str]:
        return [value.decode("utf-8") if isinstance(value, bytes) else value for value in values]
