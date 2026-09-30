"""A duplicate delivery of a running job (Redis visibility_timeout re-delivery) must not start a
second pipeline run: on 2026-09-30 the first run deleted the source and the duplicate then
failed, flipping a finished 100-short job to "error"."""

import asyncio

import worker


class _FakeRedis:
    def __init__(self):
        self.data = {}

    def exists(self, key):
        return key in self.data

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    def delete(self, key):
        self.data.pop(key, None)


def test_duplicate_delivery_of_running_job_is_skipped(monkeypatch):
    fake = _FakeRedis()
    fake.data["job:j1:running"] = "1"  # first delivery still running
    calls = []

    async def fake_guarded(*args, **kwargs):
        calls.append(args)
        return {"status": "done"}

    monkeypatch.setattr(worker, "_redis", fake)
    monkeypatch.setattr(worker, "_process_video_guarded", fake_guarded)

    result = asyncio.run(worker._process_video_async("j1", "https://example.com/v", {}))

    assert result == {"status": "duplicate"}
    assert calls == []
    assert "job:j1:running" in fake.data  # the running job's lock is left alone


def test_running_lock_taken_and_released_around_the_pipeline(monkeypatch):
    fake = _FakeRedis()
    seen_lock = []

    async def fake_guarded(*args, **kwargs):
        seen_lock.append("job:j2:running" in fake.data)
        return {"status": "done"}

    monkeypatch.setattr(worker, "_redis", fake)
    monkeypatch.setattr(worker, "_process_video_guarded", fake_guarded)

    assert asyncio.run(worker._process_video_async("j2", "https://example.com/v", {})) == {"status": "done"}
    assert seen_lock == [True]
    assert "job:j2:running" not in fake.data


def test_broker_visibility_timeout_exceeds_task_time_limit():
    vt = worker.celery_app.conf.broker_transport_options["visibility_timeout"]
    assert vt > worker.celery_app.conf.task_time_limit
