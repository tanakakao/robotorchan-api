"""Durable Study updates with one outstanding proposal per Study."""

import sqlite3
from hashlib import sha256
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Header, Query, Response

from . import study_native as native
from .datasets import ResourceError
from .model_contracts import REGRESSION
from .model_native import installed, training_data
from .models import Worker, get_model
from .outputs import capture
from .queue import JobState, details, reserve
from .queue import cancel as request_cancel
from .resources import Resources, now
from .settings import Settings
from .study_native import Ask, Change, Snapshot, Study, StudyInput, Tell, Trial

Key = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


class AskJob(JobState):
    study_id: str
    operation: Literal["ask"]
    revision: int
    result: Change | None


def load(db: sqlite3.Connection, key: str) -> Snapshot:
    row = db.execute("SELECT snapshot FROM studies WHERE id=?", (key,)).fetchone()
    if not row:
        raise ResourceError(404)
    return Snapshot.model_validate_json(row[0])


def study_job(store: Resources, key: str, cancel: bool = False) -> AskJob | None:
    with store.transaction(cancel) as db:
        row = db.execute(
            "SELECT r.id,r.study_id,s.project_id,r.digest,r.operation,r.status,r.revision,r.created_at,r.result,r.error FROM study_requests r JOIN studies s ON r.study_id=s.id WHERE r.id=? AND r.operation='ask'",
            (key,),
        ).fetchone()
        if not row:
            return None
        status = row["status"]
        if cancel:
            status = request_cancel(db, "study_requests", key, status)
        metadata = details(db, key, status)
        job = AskJob.model_validate(
            dict(row)
            | metadata
            | {
                "status": status,
                "result": Change.model_validate_json(row["result"]) if row["result"] else None,
            }
        )
        return job


def fail(store: Resources, key: str, error: str) -> None:
    with store.transaction(True) as db:
        db.execute(
            "UPDATE study_requests SET status='failed',error=? WHERE id=? AND status IN ('queued','running')",
            (error, key),
        )


def save(db: sqlite3.Connection, snapshot: Snapshot) -> None:
    db.execute(
        "UPDATE studies SET snapshot=? WHERE id=?", (snapshot.model_dump_json(), snapshot.study.id)
    )


def run_ask(settings: dict, key: str) -> None:
    """Compute without holding the database lock. Cancellation wins until publication."""
    store = Resources(Settings(**settings))
    with store.transaction(True) as db:
        if not db.execute(
            "SELECT 1 FROM study_requests WHERE id=? AND status='running'", (key,)
        ).fetchone():
            return
        study_id, revision = db.execute(
            "SELECT study_id,revision FROM study_requests WHERE id=?", (key,)
        ).fetchone()
        snapshot = load(db, study_id)
    try:
        result = native.advance(snapshot)
    except Exception:
        fail(store, key, "ask_failed")
        return
    with store.transaction(True) as db:
        if db.execute(
            "UPDATE study_requests SET status='succeeded',result=? WHERE id=? AND status='running'",
            (result.model_dump_json(), key),
        ).rowcount:
            if load(db, study_id).study.revision != revision:
                raise ResourceError(409)
            save(db, snapshot)
            capture(db, key)


def previous(db: sqlite3.Connection, key: str | None, digest: str) -> sqlite3.Row | None:
    if key is None:
        return None
    row = db.execute(
        "SELECT id,digest,result FROM study_requests WHERE request_key=?", (key,)
    ).fetchone()
    if (row and row["digest"] != digest) or db.execute(
        "SELECT 1 FROM jobs WHERE request_key=? UNION ALL SELECT 1 FROM runs WHERE request_key=?",
        (key, key),
    ).fetchone():
        raise ResourceError(409)
    return row


def check(db: sqlite3.Connection, study_id: str, body: Ask) -> Snapshot:
    snapshot = load(db, study_id)
    pending = body.trial_id if isinstance(body, Tell) else None
    if snapshot.study.revision != body.revision or snapshot.study.pending_trial_id != pending:
        raise ResourceError(409)
    if not pending and len(snapshot.trials) >= 128:
        raise ResourceError(409)
    if db.execute(
        "SELECT 1 FROM study_requests WHERE study_id=? AND status IN ('queued','running','cancel_requested')",
        (study_id,),
    ).fetchone():
        raise ResourceError(409)
    if not installed():
        raise ResourceError(503)
    return snapshot


def enqueue(worker: Worker, study_id: str, body: Ask, key: str | None) -> str:
    digest = sha256(f"ask:{study_id}:{body.revision}".encode()).hexdigest()
    job_id = uuid4().hex
    with worker.store.transaction(True) as db:
        if row := previous(db, key, digest):
            return row["id"]
        check(db, study_id, body)
        reserve(db, job_id, "study_requests", worker.store.settings.max_jobs)
        db.execute(
            "INSERT INTO study_requests VALUES (?,?,?,?,'ask','queued',?,?,NULL,NULL)",
            (job_id, study_id, key, digest, body.revision, now()),
        )
    worker.dispatcher.wake.set()
    return job_id


def study_router(worker: Worker) -> APIRouter:
    """Authenticated routes sharing the model worker and job namespace."""
    router = APIRouter(prefix="/api/v1", tags=["Studies"])
    store = worker.store

    @router.post("/projects/{project_id}/studies", status_code=201)
    def create(project_id: str, body: StudyInput) -> Study:
        with store.transaction() as db:
            store.project(db, project_id)
        if not installed():
            raise ResourceError(503)
        try:
            snapshot = native.create(project_id, body)
            if body.history_model_id:
                model = get_model(store, body.history_model_id)
                if model.project_id != project_id:
                    raise ResourceError(404)
                if model.type != REGRESSION or model.inputs != list(body.bounds):
                    raise ResourceError(422)
                x, y = training_data(store, model)
                if len(x) >= 128:
                    raise ResourceError(413)
                native.import_history(snapshot, model.dataset_checksum, x, y)
        except (TypeError, ValueError):
            raise ResourceError(422) from None
        with store.transaction(True) as db:
            if (
                body.history_model_id
                and not db.execute(
                    "SELECT 1 FROM models WHERE id=? AND project_id=?",
                    (body.history_model_id, project_id),
                ).fetchone()
            ):
                raise ResourceError(409)
            db.execute(
                "INSERT INTO studies VALUES (?,?,?)",
                (snapshot.study.id, project_id, snapshot.model_dump_json()),
            )
        return snapshot.study

    @router.get("/projects/{project_id}/studies")
    def studies(
        project_id: str,
        limit: int = Query(50, ge=1, le=100),
        offset: int = Query(0, ge=0, le=2**63 - 1),
    ) -> list[Study]:
        with store.transaction() as db:
            store.project(db, project_id)
            return [
                Snapshot.model_validate_json(row[0]).study
                for row in db.execute(
                    "SELECT snapshot FROM studies WHERE project_id=? ORDER BY rowid LIMIT ? OFFSET ?",
                    (project_id, limit, offset),
                )
            ]

    @router.get("/studies/{study_id}")
    def get(study_id: str) -> Study:
        with store.transaction() as db:
            return load(db, study_id).study

    @router.get("/studies/{study_id}/trials")
    def trials(study_id: str) -> list[Trial]:
        with store.transaction() as db:
            return load(db, study_id).trials

    @router.post("/studies/{study_id}/ask", status_code=202)
    def ask(study_id: str, body: Ask, response: Response, key: Key = None) -> AskJob:
        job_id = enqueue(worker, study_id, body, key)
        response.headers["Location"] = f"/api/v1/jobs/{job_id}"
        job = study_job(store, job_id)
        if job is None:
            raise ResourceError(503)
        return job

    @router.post("/studies/{study_id}/tell")
    def tell(study_id: str, body: Tell, key: Key = None) -> Change:
        digest = sha256(f"tell:{study_id}:{body.model_dump_json()}".encode()).hexdigest()
        with store.transaction() as db:
            if row := previous(db, key, digest):
                return Change.model_validate_json(row["result"])
            snapshot = check(db, study_id, body)
        result = native.advance(snapshot, body)
        with store.transaction(True) as db:
            if row := previous(db, key, digest):
                return Change.model_validate_json(row["result"])
            check(db, study_id, body)
            save(db, snapshot)
            operation_id = uuid4().hex
            db.execute(
                "INSERT INTO study_requests VALUES (?,?,?,?,'tell','succeeded',?,?,?,NULL)",
                (
                    operation_id,
                    study_id,
                    key,
                    digest,
                    body.revision,
                    now(),
                    result.model_dump_json(),
                ),
            )
            capture(db, operation_id)
        return result

    return router
