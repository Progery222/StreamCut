import json

import pytest
from fastapi import HTTPException
from models.schemas import CreateBatchRequest, CreateJobRequest, JobStatus, StopResponse
from services.jobs import ACTIVE_JOBS_KEY, JobService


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

    def exists(self, key):
        return 1 if key in self.values else 0

    def sadd(self, key, value):
        self.sets.setdefault(key, set()).add(value)

    def delete(self, *keys):
        removed = 0
        for k in keys:
            if k in self.values:
                del self.values[k]
                removed += 1
            if k in self.sets:
                del self.sets[k]
                removed += 1
        return removed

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


class FakeControl:
    def __init__(self):
        self.revoked = []

    def revoke(self, id_or_list, terminate=False, signal=None):
        self.revoked.append((id_or_list, terminate, signal))


class FakeCelery:
    def __init__(self):
        self.tasks = []
        self.control = FakeControl()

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


def _seed_job(redis, job_id, owner, status):
    redis.set(f"job:{job_id}:owner", owner)
    redis.setex(f"job:{job_id}:state", 0, json.dumps({"status": status, "progress": 50, "message": ""}))
    redis.sadd(ACTIVE_JOBS_KEY, job_id)
    redis.sadd(f"user_jobs:{owner}", job_id)


@pytest.fixture
def _no_slot_release(monkeypatch):
    """Slot-release helpers use their own module-level Redis; stub them out (idempotent no-ops)."""
    import services.gpu_gate as gpu_gate
    import worker

    monkeypatch.setattr(worker, "_release_batch_slot", lambda *_a, **_k: None)
    monkeypatch.setattr(gpu_gate, "release_gpu_slots", lambda *_a, **_k: None)


def test_stop_job_sets_sentinel_revokes_and_marks_error(_no_slot_release):
    redis = FakeRedis()
    celery = FakeCelery()
    service = JobService(redis, celery)
    _seed_job(redis, "job-1", "alice", "rendering")

    resp = service.stop_job("job-1", "alice")

    assert isinstance(resp, StopResponse)
    assert resp.stopped == ["job-1"]
    assert resp.already_terminal == []
    assert resp.total == 1
    # Sticky sentinel present, task revoked with SIGTERM/terminate.
    assert redis.get("job:job-1:stopped") == "1"
    assert celery.control.revoked[0] == ("job-1", True, "SIGTERM")
    # State overwritten to stopped error; dropped from active + user index; owner kept.
    state = json.loads(redis.get("job:job-1:state"))
    assert state["status"] == "error"
    assert state["error"] == "stopped"
    assert "job-1" not in redis.smembers(ACTIVE_JOBS_KEY)
    assert "job-1" not in redis.smembers("user_jobs:alice")
    assert redis.get("job:job-1:owner") == "alice"


def test_stop_job_terminal_is_noop():
    redis = FakeRedis()
    celery = FakeCelery()
    service = JobService(redis, celery)
    _seed_job(redis, "job-1", "alice", "done")

    resp = service.stop_job("job-1", "alice")

    assert resp.stopped == []
    assert resp.already_terminal == ["job-1"]
    assert celery.control.revoked == []
    assert redis.get("job:job-1:stopped") is None
    assert json.loads(redis.get("job:job-1:state"))["status"] == "done"


def test_stop_job_rejects_wrong_owner():
    redis = FakeRedis()
    service = JobService(redis, FakeCelery())
    _seed_job(redis, "job-1", "alice", "rendering")

    with pytest.raises(HTTPException) as exc:
        service.stop_job("job-1", "bob")
    assert exc.value.status_code == 403


def test_stop_batch_mixes_terminal_and_active(_no_slot_release):
    redis = FakeRedis()
    celery = FakeCelery()
    service = JobService(redis, celery)
    redis.setex("batch:b1:owner", 0, "alice")
    _seed_job(redis, "job-a", "alice", "rendering")
    _seed_job(redis, "job-b", "alice", "done")
    redis.sadd("batch:b1", "job-a")
    redis.sadd("batch:b1", "job-b")

    resp = service.stop_batch("b1", "alice")

    assert resp.total == 2
    assert resp.stopped == ["job-a"]
    assert resp.already_terminal == ["job-b"]
    assert redis.get("job:job-a:stopped") == "1"
    assert redis.get("job:job-b:stopped") is None


def test_stop_batch_empty_is_idempotent():
    redis = FakeRedis()
    service = JobService(redis, FakeCelery())
    redis.setex("batch:b1:owner", 0, "alice")

    resp = service.stop_batch("b1", "alice")

    assert resp == StopResponse(stopped=[], already_terminal=[], total=0)


def test_create_job_rolls_back_redis_on_enqueue_error():
    class FailingCelery(FakeCelery):
        def send_task(self, name, args, task_id):
            raise RuntimeError("broker mismatch")

    redis = FakeRedis()
    service = JobService(redis, FailingCelery())

    with pytest.raises(RuntimeError, match="broker mismatch"):
        service.create_job(CreateJobRequest(url="https://example.com/video"), "alice")

    assert redis.smembers(ACTIVE_JOBS_KEY) == set()
    assert redis.smembers("user_jobs:alice") == set()
    assert redis.values == {}
