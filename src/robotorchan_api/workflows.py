"""Transactional DAG coordinator. Numerical work stays in existing job processes."""

import sqlite3
from uuid import uuid4

from .datasets import ResourceError
from .model_native import installed
from .model_contracts import REGRESSION, Spec
from .models import submit_model
from .operation_contracts import (
    DatasetRef,
    Measurement,
    Monitoring,
    Report,
    Rotor,
    Scenarios,
    describe,
)
from .operations import submit_operation
from .outputs import read_output
from .queue import check_namespace, cancel
from .resources import Resources, now
from .workflow_contracts import Definition, Graph, Node, NodeState, Sensor, Train, UQ, WorkflowRun

ACTIVE = ("running", "cancel_requested")
PENDING = ("queued", *ACTIVE)


def validate(db: sqlite3.Connection, project: str, graph: Graph) -> None:
    widths = {}
    for n in graph.nodes:
        if isinstance(n, Train):
            row = db.execute(
                "SELECT spec FROM models WHERE id=? AND project_id=?", (n.model_id, project)
            ).fetchone()
            if not row:
                raise ResourceError(404)
            spec = Spec.model_validate_json(row[0])
            if spec.type != REGRESSION:
                raise ResourceError(422)
            widths[n.id] = len(spec.inputs)
    for n in graph.nodes:
        if isinstance(n, UQ) and any(
            len(p) != widths[graph.bindings(n.id)["model"]] for p in n.points
        ):
            raise ResourceError(422)
    for op in {n.operation for n in graph.nodes}:
        available = installed() if op == "fit" else describe(op).available
        if not available:
            raise ResourceError(503)


def register(store: Resources, project: str, graph: Graph) -> Definition:
    with store.transaction(True) as db:
        store.project(db, project)
        validate(db, project, graph)
        item = Definition(
            **graph.model_dump(), id=uuid4().hex, project_id=project, created_at=now()
        )
        db.execute(
            "INSERT INTO workflows VALUES (?,?,?)", (item.id, project, item.model_dump_json())
        )
        return item


def definition(db: sqlite3.Connection, key: str) -> Definition:
    row = db.execute("SELECT definition FROM workflows WHERE id=?", (key,)).fetchone()
    if not row:
        raise ResourceError(404)
    return Definition.model_validate_json(row[0])


def start(store: Resources, key: str, version: int, request_key: str | None) -> WorkflowRun:
    with store.transaction(True) as db:
        graph = definition(db, key)
        if version != graph.version:
            raise ResourceError(409)
        check_namespace(db, "workflow_runs", request_key)
        row = db.execute(
            "SELECT workflow_id,snapshot FROM workflow_runs WHERE request_key=?", (request_key,)
        ).fetchone()
        if row:
            if row[0] != key:
                raise ResourceError(409)
            return WorkflowRun.model_validate_json(row[1])
        validate(db, graph.project_id, graph)
        if (
            db.execute(
                "SELECT count(*) FROM workflow_runs WHERE status IN ('running','cancel_requested')"
            ).fetchone()[0]
            >= store.settings.max_jobs
        ):
            raise ResourceError(429)
        run = WorkflowRun(
            id=uuid4().hex,
            project_id=graph.project_id,
            workflow_id=key,
            version=version,
            created_at=now(),
            nodes={k: NodeState() for k in graph.order()},
        )
        db.execute(
            "INSERT INTO workflow_runs VALUES (?,?,?,?,?)",
            (run.id, key, request_key, run.status, run.model_dump_json()),
        )
        return run


def submit(
    db: sqlite3.Connection, store: Resources, graph: Definition, run: WorkflowRun, node: Node
) -> str:
    refs = {port: run.nodes[src] for port, src in graph.bindings(node.id).items()}
    if isinstance(node, Train):
        return submit_model(db, store, node.model_id, node.seed, None)
    if isinstance(node, UQ):
        ref = refs["model"]
        body = Scenarios(model_id=ref.resource_id, version=ref.version, points=node.points)
    elif isinstance(node, Sensor):
        body = Rotor(**node.model_dump(exclude={"operation", "id"}))
    else:
        body = Monitoring(
            **{k: DatasetRef(dataset_id=v.resource_id, version=v.version) for k, v in refs.items()},
            features=["acceleration"],
            alpha=node.alpha,
            scale_floor=node.scale_floor,
        )
    return submit_operation(db, store, graph.project_id, node.operation, body)


def refresh(db: sqlite3.Connection, node: Node, state: NodeState, stop: bool) -> None:
    table = "jobs" if isinstance(node, Train) else "runs"
    state.status, state.error = db.execute(
        f"SELECT status,error FROM {table} WHERE id=?", (state.job_id,)
    ).fetchone()
    if stop and state.status in PENDING:
        state.status = cancel(db, table, state.job_id, state.status)
    if state.status != "succeeded":
        return
    if isinstance(node, Train):
        state.resource_id, state.version, state.artifact_id = db.execute(
            "SELECT model_id,version,artifact_id FROM trained WHERE job_id=?", (state.job_id,)
        ).fetchone()
    else:
        state.artifact_id = state.job_id
        if isinstance(node, Sensor):
            result = Report.model_validate_json(read_output(db, state.job_id)[1]).result
            if not isinstance(result, Measurement):
                raise ResourceError(503)
            state.resource_id, state.version = result.dataset_id, result.version


def save(db: sqlite3.Connection, run: WorkflowRun) -> None:
    db.execute(
        "UPDATE workflow_runs SET status=?,snapshot=? WHERE id=?",
        (run.status, run.model_dump_json(), run.id),
    )


def advance(db: sqlite3.Connection, store: Resources, run: WorkflowRun) -> None:
    """Publish each child ID in the same transaction that reserves the job."""
    graph = definition(db, run.workflow_id)
    nodes = {n.id: n for n in graph.nodes}
    stopping = run.status == "cancel_requested"
    for key, state in run.nodes.items():
        try:
            if state.status in PENDING:
                refresh(db, nodes[key], state, stopping)
            if state.status == "waiting":
                if stopping:
                    state.status = "cancelled"
                elif any(
                    run.nodes[src].status != "succeeded" for src in graph.bindings(key).values()
                ):
                    state.status = "skipped"
                    state.error = "dependency_failed"
                else:
                    state.job_id = submit(db, store, graph, run, nodes[key])
                    state.status = "queued"
            if state.status in PENDING:
                break
        except (ResourceError, ValueError) as exc:
            if isinstance(exc, ResourceError) and exc.status == 429:
                break
            state.status = "failed"
            state.error = (
                f"resource_{exc.status}" if isinstance(exc, ResourceError) else "invalid_binding"
            )
    else:
        statuses = {s.status for s in run.nodes.values()}
        if statuses == {"succeeded"}:
            run.status = "succeeded"
        elif stopping:
            run.status = "cancelled"
        else:
            run.status = "failed"
        run.finished_at = now()
    save(db, run)


def tick(db: sqlite3.Connection, store: Resources) -> None:
    rows = db.execute(
        "SELECT snapshot FROM workflow_runs WHERE status IN ('running','cancel_requested') ORDER BY rowid"
    ).fetchall()
    for row in rows:
        advance(db, store, WorkflowRun.model_validate_json(row[0]))


def lookup(store: Resources, key: str, stop: bool = False) -> WorkflowRun:
    with store.transaction(stop) as db:
        row = db.execute("SELECT snapshot FROM workflow_runs WHERE id=?", (key,)).fetchone()
        if not row:
            raise ResourceError(404)
        run = WorkflowRun.model_validate_json(row[0])
        if not stop and run.status in ACTIVE:
            # Dispatcher snapshots advance between children. Show a live claim too.
            for state in run.nodes.values():
                if state.status == "queued":
                    row = db.execute(
                        "SELECT status FROM active_jobs WHERE id=?", (state.job_id,)
                    ).fetchone()
                    if row:
                        state.status = row[0]
        if stop and run.status != "cancelled":
            if run.status not in ACTIVE:
                raise ResourceError(409)
            run.status = "cancel_requested"
            advance(db, store, run)
        return run
