"""Persistent, revision-gated extension execution over the shared job queue."""

import platform
import sqlite3
import warnings
from hashlib import sha256
from importlib.metadata import version
from threading import Event
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, Response

from .datasets import Column, Dataset, ResourceError, Upload
from .model_contracts import REGRESSION
from .operation_contracts import (
    REGISTRY,
    Measurement,
    Monitoring,
    Operation,
    Report,
    Request,
    Rotor,
    Run,
    Scenarios,
    Simulation,
    describe,
)
from .outputs import read_output, trained_version
from .queue import check_namespace, cancel, details, reserve
from .resources import Resources, now
from .settings import Settings


def run_info(store: Resources, key: str, stop: bool = False) -> Run | None:
    with store.transaction(stop) as db:
        row = db.execute(
            "SELECT id,project_id,operation,digest,created_at,status,error FROM runs WHERE id=?",
            (key,),
        ).fetchone()
        if not row:
            return None
        values = dict(row)
        if stop:
            values["status"] = cancel(db, "runs", key, row["status"])
        result = None
        if values["status"] == "succeeded":
            result = Report.model_validate_json(read_output(db, key)[1]).result
        return Run(
            **values,
            **details(db, key, values["status"]),
            result=result,
            artifact_id=key if result else None,
        )


def validate(db: sqlite3.Connection, project: str, body: Request) -> list[Dataset]:
    """Resolve exact project-scoped bindings before reserving any work."""
    if isinstance(body, Scenarios):
        spec, _, _ = trained_version(db, body.model_id, body.version)
        if spec.project_id != project:
            raise ResourceError(404)
        if spec.type != REGRESSION or any(len(p) != len(spec.inputs) for p in body.points):
            raise ResourceError(422)
    items = []
    if isinstance(body, Monitoring):
        schema = None
        for ref in (body.training, body.calibration, body.evaluation):
            item = Resources.lookup(db, ref.dataset_id, ref.version)
            if item.project_id != project:
                raise ResourceError(404)
            if item.shape[0] > 2048:
                raise ResourceError(413)
            cols = {c.name: c for c in item.columns}
            if not set(body.features) <= cols.keys():
                raise ResourceError(422)
            selected = [cols[k] for k in body.features]
            if any(c.dtype == "string" or c.role != "input" for c in selected) or (
                schema and selected != schema
            ):
                raise ResourceError(422)
            schema = selected
            items.append(item)
        if len({item.checksum for item in items}) != 3:
            raise ResourceError(422)
    return items


def enqueue(
    store: Resources, project: str, operation: str, body: Request, request_key: str | None
) -> str:
    with store.transaction(True) as db:
        return submit_operation(db, store, project, operation, body, request_key)


def submit_operation(
    db: sqlite3.Connection,
    store: Resources,
    project: str,
    operation: str,
    body: Request,
    request_key: str | None = None,
) -> str:
    """Reserve an operation atomically with its caller's metadata."""
    if operation == "reliability":
        raise ResourceError(503)
    if operation not in REGISTRY:
        raise ResourceError(404)
    if not isinstance(body, REGISTRY[operation][1]):
        raise ResourceError(422)
    payload = body.model_dump_json()
    digest = sha256(f"{project}:{operation}:{payload}".encode()).hexdigest()
    store.project(db, project)
    old = db.execute("SELECT id,digest FROM runs WHERE request_key=?", (request_key,)).fetchone()
    if old:
        if old[1] != digest:
            raise ResourceError(409)
        return old[0]
    check_namespace(db, "runs", request_key)
    if not describe(operation).available:
        raise ResourceError(503)
    refs = validate(db, project, body)
    key = uuid4().hex
    reserve(db, key, "runs", store.settings.max_jobs)
    binding = (body.model_id, body.version) if isinstance(body, Scenarios) else (None, None)
    db.execute(
        "INSERT INTO runs VALUES (?,?,?,?,?,?,'queued',?,NULL,?,?)",
        (key, project, operation, payload, request_key, digest, now(), *binding),
    )
    db.executemany(
        "INSERT INTO run_datasets VALUES (?,?,?,?)",
        [(key, item.id, item.version, item.checksum) for item in refs],
    )
    return key


def run_operation(settings: dict, key: str) -> None:
    """Recheck dependencies after restart, compute outside locks and publish once."""
    from . import operation_native as native

    store = Resources(Settings(**settings))
    with store.transaction() as db:
        row = db.execute(
            "SELECT operation,project_id,request FROM runs WHERE id=? AND status='running'", (key,)
        ).fetchone()
        if not row:
            return
        operation, project, payload = row
    error = "operation_failed"
    try:
        info = describe(operation)
        if not info.available:
            raise ImportError
        body = REGISTRY[operation][1].model_validate_json(payload)
        runtime = info.dependencies | {
            "revision": info.revision,
            "api": version("robotorchan-api"),
            "python": platform.python_version(),
            "system": platform.system(),
        }
        with warnings.catch_warnings(record=True) as notes:
            warnings.simplefilter("always")
            if isinstance(body, Scenarios):
                result = native.regression(store, operation, body)
            elif isinstance(body, Monitoring):
                result = native.monitoring(store, key, body)
            elif isinstance(body, Simulation):
                result = native.simulate(body)
            else:
                csv, unit = native.rotor(body)
        with store.transaction(True) as db:
            if not db.execute(
                "UPDATE runs SET status='succeeded' WHERE id=? AND status='running'", (key,)
            ).rowcount:
                return
            if isinstance(body, Rotor):
                upload = Upload(
                    name="Rotor acceleration",
                    provenance=f"twin.rotor:{key}",
                    columns=[
                        Column(name="time_s", role="metadata", unit="s"),
                        Column(name="acceleration", unit=unit),
                    ],
                )
                item = store.publish(db, project, upload, csv)
                db.execute(
                    "INSERT INTO run_datasets VALUES (?,?,?,?)",
                    (key, item.id, item.version, item.checksum),
                )
                result = Measurement(
                    dataset_id=item.id,
                    version=item.version,
                    artifact_id=item.artifact_id,
                    sampling_rate_hz=body.sampling_rate_hz,
                    samples=item.shape[0],
                    unit=unit,
                )
            report = Report(
                id=key,
                project_id=project,
                operation=operation,
                request=body,
                result=result,
                runtime=runtime,
                warnings=sorted({w.category.__name__ for w in notes}),
            )
            data = report.model_dump_json().encode()
            db.execute("INSERT INTO outputs VALUES (?,?,?)", (key, sha256(data).hexdigest(), data))
        return
    except ImportError:
        error = "dependency_unavailable"
    except ResourceError:
        error = "resource_unavailable"
    except Exception:
        error = "operation_failed"
    with store.transaction(True) as db:
        db.execute(
            "UPDATE runs SET status='failed',error=? WHERE id=? AND status='running'", (error, key)
        )


def operation_router(
    store: Resources, wake: Event, *, planned: tuple[Operation, ...] = ()
) -> APIRouter:
    """Accept server-defined preview schemas without authorizing new executors."""
    reserved = {*REGISTRY, "reliability"}
    for item in planned:
        if item.available or item.status != "planned" or item.id in reserved:
            raise ValueError("Expected a distinct, non-executable operation")
        reserved.add(item.id)
    router = APIRouter(prefix="/api/v1", tags=["Operations"])

    @router.get("/catalog/operations")
    def operations() -> list[Operation]:
        return [describe(k) for k in (*REGISTRY, "reliability")] + list(planned)

    @router.post("/projects/{project_id}/operations/{operation_id}/runs", status_code=202)
    def submit(
        project_id: str,
        operation_id: str,
        body: Request,
        response: Response,
        idempotency_key: Annotated[str | None, Header(min_length=1, max_length=128)] = None,
    ) -> Run:
        if any(item.id == operation_id for item in planned):
            raise ResourceError(503)
        key = enqueue(store, project_id, operation_id, body, idempotency_key)
        wake.set()
        response.headers["Location"] = f"/api/v1/jobs/{key}"
        job = run_info(store, key)
        if job is None:
            raise ResourceError(503)
        return job

    return router
