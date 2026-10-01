"""A running job must not be re-delivered by the Redis broker (visibility_timeout) while it is
still within task_time_limit: on 2026-09-30 a >1 h job ran twice, the first run deleted the
source and the duplicate then failed, flipping a finished 100-short job to "error"."""

import worker


def test_broker_visibility_timeout_exceeds_task_time_limit():
    vt = worker.celery_app.conf.broker_transport_options["visibility_timeout"]
    assert vt > worker.celery_app.conf.task_time_limit
