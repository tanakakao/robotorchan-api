"""Training, status and small version-pinned predictions."""

from typing import Annotated

from fastapi import APIRouter, Header, Response

from .datasets import ResourceError
from .model_contracts import Classification, Fit, Job, Model, ModelInput, Predict, Regression
from .models import Worker, get_job, get_model, register
from .operation_contracts import Run
from .operations import run_info
from .optimization import resolve
from .optimization_contracts import Evaluation, Optimization, Score
from .queue import cancel as request_cancel
from .studies import AskJob, study_job


def model_router(worker: Worker) -> APIRouter:
    """Expose the local model execution service."""
    router = APIRouter(prefix="/api/v1", tags=["Models"])
    store = worker.store

    @router.post("/projects/{project_id}/models", status_code=201)
    def create(project_id: str, body: ModelInput) -> Model:
        return register(store, project_id, body)

    @router.get("/models/{model_id}")
    def model(model_id: str) -> Model:
        return get_model(store, model_id)

    @router.post("/models/{model_id}/fit", status_code=202)
    def fit(
        model_id: str,
        body: Fit,
        response: Response,
        idempotency_key: Annotated[str | None, Header(min_length=1, max_length=128)] = None,
    ) -> Job:
        job = worker.enqueue(model_id, body.seed, idempotency_key)
        response.headers["Location"] = f"/api/v1/jobs/{job.id}"
        return job

    @router.get("/jobs/{job_id}")
    def job(job_id: str) -> Job | AskJob | Run:
        return run_info(store, job_id) or study_job(store, job_id) or get_job(store, job_id)

    @router.post("/jobs/{job_id}/cancel")
    def cancel(job_id: str) -> Job | AskJob | Run:
        """Suppress publication even if the native optimizer has already started."""
        if run := run_info(store, job_id, stop=True):
            return run
        if ask := study_job(store, job_id, cancel=True):
            return ask
        with store.transaction(True) as db:
            row = db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise ResourceError(404)
            request_cancel(db, "jobs", job_id, row[0])
        result = get_job(store, job_id)
        return result

    @router.post("/models/{model_id}/predict")
    def predict(model_id: str, body: Predict) -> Regression | Classification:
        return worker.predict(model_id, body)

    @router.post("/models/{model_id}/acquisitions/evaluate")
    def evaluate(model_id: str, body: Evaluation) -> Score:
        """Evaluate one joint batch in the original input coordinates."""
        return worker.evaluate(model_id, body)

    @router.post("/projects/{project_id}/optimizations", status_code=202)
    def optimize(
        project_id: str,
        body: Optimization,
        response: Response,
        idempotency_key: Annotated[str | None, Header(min_length=1, max_length=128)] = None,
    ) -> Job:
        """Submit bounded native candidate generation for one trained model version."""
        resolve(store, body.model_id, body, project_id)
        job = worker.enqueue(body.model_id, body.seed, idempotency_key, body)
        response.headers["Location"] = f"/api/v1/jobs/{job.id}"
        return job

    return router
