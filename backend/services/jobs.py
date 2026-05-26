import json
import uuid
from collections.abc import Iterable
from typing import Any

from config import settings
from fastapi import HTTPException
from models.schemas import BatchResponse, CreateBatchRequest, CreateJobRequest, JobResponse, JobStatus
from redis import Redis

JOB_STATE_TTL_SECONDS = settings.job_state_ttl_seconds
BATCH_TTL_SECONDS = settings.batch_ttl_seconds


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

    def ensure_job_owner(self, job_id: str, username: str) -> None:
        owner = _decode(self.redis.get(f"job:{job_id}:owner"))
        if owner and owner != username:
            raise HTTPException(status_code=403, detail="Нет доступа")

    def ensure_batch_owner(self, batch_id: str, username: str) -> None:
        owner = _decode(self.redis.get(f"batch:{batch_id}:owner"))
        if owner and owner != username:
            raise HTTPException(status_code=403, detail="Нет доступа")

    def create_job(self, request: CreateJobRequest, username: str) -> JobResponse:
        job_id = str(uuid.uuid4())
        options = _request_options(request, username)
        options["srt_timecodes"] = request.srt_timecodes

        self.set_job_state(job_id, "pending", 0, "Задача создана, ожидает обработки")
        self.redis.set(f"job:{job_id}:owner", username)
        self.enqueue_process_video(job_id, request.url, options)

        return JobResponse(
            job_id=job_id,
            status=JobStatus.PENDING,
            message="Задача создана",
            progress=0,
            video_title=None,
            post_collection_id=None,
        )

    def create_batch(self, request: CreateBatchRequest, username: str) -> BatchResponse:
        batch_id = str(uuid.uuid4())
        options = _request_options(request, username)
        jobs = []

        for url in request.urls:
            job_id = str(uuid.uuid4())
            self.set_job_state(job_id, "pending", 0, "В очереди")
            self.redis.set(f"job:{job_id}:owner", username)
            self.redis.sadd(f"batch:{batch_id}", job_id)
            self.redis.setex(f"job:{job_id}:batch", BATCH_TTL_SECONDS, batch_id)
            self.enqueue_process_video(job_id, url, options)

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

    def list_user_jobs(self, username: str) -> list[JobResponse]:
        jobs = []
        for key in self.redis.scan_iter("job:*:owner"):
            if _decode(self.redis.get(key)) == username:
                decoded_key = _decode(key)
                if not decoded_key:
                    continue
                job_id = decoded_key.split(":")[1]
                raw = self.redis.get(f"job:{job_id}:state")
                if raw:
                    jobs.append(_job_response(job_id, json.loads(raw)))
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
        count = 0
        for key in self.redis.scan_iter("job:*:state"):
            raw = self.redis.get(key)
            if raw:
                data = json.loads(raw)
                if data.get("status") not in ("done", "error"):
                    count += 1
        return count

    @staticmethod
    def _decode_many(values: Iterable[bytes | str]) -> list[str]:
        return [value.decode("utf-8") if isinstance(value, bytes) else value for value in values]
