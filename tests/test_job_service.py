import json

import pytest
from fastapi import HTTPException
from models.schemas import CreateBatchRequest, CreateJobRequest, JobStatus
from services.jobs import JobService


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.sets = {}

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value

    def setex(self, key, _ttl, value):
        self.values[key] = value

    def sadd(self, key, value):
        self.sets.setdefault(key, set()).add(value)

    def srem(self, key, *values):
        s = self.sets.get(key)
        if s:
            for v in values:
                s.discard(v)

    def scard(self, key):
        return len(self.sets.get(key, set()))

    def smembers(self, key):
        return self.sets.get(key, set())

    def mget(self, keys):
        return [self.values.get(k) for k in keys]

    def scan_iter(self, pattern):
        prefix = pattern.rstrip("*")
        for key in self.values:
            if key.startswith(prefix):
                yield key


class FakeCelery:
    def __init__(self):
        self.tasks = []

    def send_task(self, name, args, task_id):
        self.tasks.append({"name": name, "args": args, "task_id": task_id})


def test_create_job_persists_owner_state_and_enqueues_task():
    redis = FakeRedis()
    celery = FakeCelery()
    service = JobService(redis, celery)

    response = service.create_job(CreateJobRequest(url="https://example.com/video"), "alice")

    assert response.status == JobStatus.PENDING
    assert redis.get(f"job:{response.job_id}:owner") == "alice"
    assert json.loads(redis.get(f"job:{response.job_id}:state"))["status"] == "pending"
    assert celery.tasks[0]["name"] == "process_video"
    assert celery.tasks[0]["task_id"] == response.job_id


def test_get_job_rejects_wrong_owner():
    redis = FakeRedis()
    service = JobService(redis, FakeCelery())
    redis.set("job:job-1:owner", "alice")

    with pytest.raises(HTTPException) as exc:
        service.get_job("job-1", "bob")

    assert exc.value.status_code == 403


def test_create_batch_tracks_jobs_and_owner():
    redis = FakeRedis()
    celery = FakeCelery()
    service = JobService(redis, celery)

    response = service.create_batch(
        CreateBatchRequest(urls=["https://example.com/a", "https://example.com/b"]), "alice"
    )

    assert response.total == 2
    assert redis.get(f"batch:{response.batch_id}:owner") == "alice"
    assert len(redis.smembers(f"batch:{response.batch_id}")) == 2
    assert len(celery.tasks) == 2
