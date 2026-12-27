"""Exercise SQLite claim races and real spawn failures without replacement handlers."""

import multiprocessing
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path
from time import monotonic, sleep

import pytest
from test_models import server, wait

from robotorchan_api import storage
from robotorchan_api.datasets import ResourceError
from robotorchan_api.models import Worker
from robotorchan_api.queue import claim, reserve
from robotorchan_api.resources import Resources
from robotorchan_api.settings import Settings
from robotorchan_api.studies import enqueue, study_job
from robotorchan_api.study_native import Ask


def test_claim(tmp_path: Path) -> None:
    store = Resources(Settings(data_dir=tmp_path))
    storage.migrate(store.database)
    with store.transaction(True) as db:
        db.execute("INSERT INTO projects VALUES ('p','test','',1,'t','t')")
        db.execute("INSERT INTO studies VALUES ('s','p','{}')")
        reserve(db, "j", "study_requests", 1)
        db.execute(
            "INSERT INTO study_requests VALUES ('j','s',NULL,'d','ask','queued',0,'t',NULL,NULL)"
        )
        with pytest.raises(ResourceError) as error:
            reserve(db, "second", "jobs", 1)
        assert error.value.status == 429
    with ThreadPoolExecutor(4) as pool:
        claims = list(pool.map(claim, [store] * 4))
    assert claims.count(("j", "study_requests")) == 1 and claims.count(None) == 3
    job = study_job(store, "j")
    assert job.status == "running" and job.started_at and job.heartbeat_at
    assert study_job(store, "j", cancel=True).status == "cancel_requested"
    assert claim(store) is None


@pytest.mark.skipif(find_spec("robotorchan") is None, reason="requires pinned native Study")
def test_dispatch(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        project = c.post("projects", json={"name": "queue"}).raise_for_status().json()["id"]
        ids = [
            c.post(f"projects/{project}/studies", json={"bounds": {"x": [0, 1]}})
            .raise_for_status()
            .json()["id"]
            for _ in range(3)
        ]
    store = Resources(Settings(data_dir=tmp_path, max_jobs=2))
    worker = Worker(store)
    ask = Ask(revision=0)
    first = enqueue(worker, ids[0], ask, "one")
    second = enqueue(worker, ids[1], ask, "two")
    assert enqueue(worker, ids[0], ask, "one") == first
    with pytest.raises(ResourceError) as error:
        enqueue(worker, ids[2], ask, "three")
    assert error.value.status == 429
    assert study_job(store, second, cancel=True).status == "cancelled"
    third = enqueue(worker, ids[2], ask, "three")
    worker.dispatcher.start()
    try:
        deadline = monotonic() + 30
        while True:
            children = [p for p in multiprocessing.active_children() if p.name == f"job-{first}"]
            if children:
                children[0].kill()
                break
            assert monotonic() < deadline
            sleep(0.02)
        while study_job(store, third).status == "queued":
            assert monotonic() < deadline
            sleep(0.05)
        crashed = study_job(store, first)
        assert crashed.status == "interrupted" and crashed.error == "worker_crash"
        assert crashed.retryable and crashed.finished_at
        assert study_job(store, third, cancel=True).status == "cancel_requested"
        while study_job(store, third).status == "cancel_requested":
            assert monotonic() < deadline
            sleep(0.05)
        assert study_job(store, third).status == "cancelled"
        next_id = enqueue(worker, ids[1], ask, "after-crash")
        deadline = monotonic() + 90
        while study_job(store, next_id).status in ("queued", "running"):
            assert monotonic() < deadline
            sleep(0.1)
        assert study_job(store, next_id).status == "succeeded"
    finally:
        worker.close()
    timed = Worker(Resources(Settings(data_dir=tmp_path, job_timeout_seconds=1)))
    key = enqueue(timed, ids[0], ask, "timeout")
    timed.dispatcher.start()
    try:
        deadline = monotonic() + 30
        while study_job(store, key).status in ("queued", "running"):
            assert monotonic() < deadline
            sleep(0.05)
        assert study_job(store, key).error == "timeout"
    finally:
        timed.close()
    # Leave a committed request for a fresh CLI to discover on startup.
    offline = Worker(store)
    retry = enqueue(offline, ids[0], ask, "retry")
    offline.pool.shutdown()
    with server(tmp_path) as c:
        done = wait(c, retry)
        assert done["status"] == "succeeded" and not done["retryable"]
        assert done["finished_at"] and done["heartbeat_at"] and done["progress"] is None
        assert done["attempt"] == 1 and done["project_id"] == project and len(done["digest"]) == 64
        assert c.post(f"jobs/{retry}/cancel").status_code == 409
        assert c.get(f"studies/{ids[2]}/trials").json() == []
        assert len(c.get(f"studies/{ids[0]}/trials").json()) == 1
