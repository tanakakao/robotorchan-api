"""Authenticated workflow resources."""

from threading import Event
from typing import Annotated

from fastapi import APIRouter, Header, Response

from . import workflows
from .resources import Resources
from .workflow_contracts import Definition, Graph, Start, WorkflowRun


def workflow_router(store: Resources, wake: Event) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["Workflows"])

    @router.post("/projects/{project_id}/workflows", status_code=201)
    def register(project_id: str, body: Graph) -> Definition:
        return workflows.register(store, project_id, body)

    @router.get("/workflows/{workflow_id}")
    def get_definition(workflow_id: str) -> Definition:
        with store.transaction() as db:
            return workflows.definition(db, workflow_id)

    @router.post("/workflows/{workflow_id}/runs", status_code=202)
    def start(
        workflow_id: str,
        body: Start,
        response: Response,
        idempotency_key: Annotated[str | None, Header(min_length=1, max_length=128)] = None,
    ) -> WorkflowRun:
        run = workflows.start(store, workflow_id, body.version, idempotency_key)
        response.headers["Location"] = f"/api/v1/workflow-runs/{run.id}"
        wake.set()
        return run

    @router.get("/workflow-runs/{run_id}")
    def get_run(run_id: str) -> WorkflowRun:
        return workflows.lookup(store, run_id)

    @router.post("/workflow-runs/{run_id}/cancel")
    def stop(run_id: str) -> WorkflowRun:
        run = workflows.lookup(store, run_id, True)
        wake.set()
        return run

    return router
