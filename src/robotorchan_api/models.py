"""SQLite-backed single-worker fit coordination and immutable model versions."""

import json
import multiprocessing
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from hashlib import sha256
from threading import BoundedSemaphore
from uuid import uuid4

from . import model_native as native
from . import optimization
from .catalog import catalog
from .datasets import ResourceError
from .model_contracts import (
    BINARY,
    MULTI_FIDELITY,
    REGRESSION,
    Classification,
    Job,
    Model,
    ModelInput,
    Predict,
    Regression,
    Spec,
    Trained,
)
from .optimization_contracts import Evaluation, Optimization, Score
from .resources import Resources, now
from .settings import Settings


def capabilities(spec: Spec) -> list[str]:
    if spec.type == BINARY:
        return ["fit", "predict_proba"]
    operations = ["fit", "marginal_posterior", "observation_noise"]
    if spec.columns[-1].role == "target":
        operations.extend(["evaluate_acquisition", "optimize"])
    return operations


def register(store: Resources, project: str, body: ModelInput) -> Model:
    """Bind a canonical descriptor to one immutable and appropriately typed table."""
    if not native.installed() or not catalog().available:
        raise ResourceError(503)
    from robotorchan.reproducibility import configuration_digest

    with store.transaction() as db:
        item = store.lookup(db, body.dataset_id, body.dataset_version)
    if item.project_id != project:
        raise ResourceError(404)
    if item.shape[0] > store.settings.max_training_rows:
        raise ResourceError(413)
    names = [*body.inputs, body.target]
    by_name = {c.name: c for c in item.columns}
    if item.shape[0] < 4 or len(set(names)) != len(names) or not set(names) <= by_name.keys():
        raise ResourceError(422)
    columns = [by_name[name] for name in names]
    if (
        any(c.dtype == "string" for c in columns)
        or any(c.role != "input" for c in columns[:-1])
        or (
            columns[-1].role != "target"
            and not (body.type == REGRESSION and columns[-1].role == "constraint")
        )
    ):
        raise ResourceError(422)
    descriptor = {
        "version": 1,
        "kind": "model",
        "type": body.type,
        "params": {"train_X": {"$ref": "X"}, "train_Y": {"$ref": "Y"}},
    }
    if body.type == MULTI_FIDELITY:
        descriptor["params"]["data_fidelities"] = [len(body.inputs) - 1]
    spec = Spec(
        **body.model_dump(),
        id=uuid4().hex,
        project_id=project,
        columns=columns,
        dataset_checksum=item.checksum,
        descriptor=descriptor,
        digest=configuration_digest(descriptor),
        created_at=now(),
    )
    x, y = native.training_data(store, spec)
    if body.type == MULTI_FIDELITY:
        levels = {row[-1] for row in x}
        if len(body.inputs) < 2 or len(levels) < 2 or min(levels) < 0 or max(levels) != 1:
            raise ResourceError(422)
    if any(isinstance(v, int) and abs(v) > 2**53 for row in x + y for v in row):
        raise ResourceError(422)
    if body.type == BINARY and (columns[-1].dtype != "int64" or {row[0] for row in y} != {0, 1}):
        raise ResourceError(422)
    with store.transaction(True) as db:
        db.execute(
            "INSERT INTO models VALUES (?,?,?,?,?)",
            (spec.id, project, item.id, item.version, spec.model_dump_json()),
        )
    return Model(**spec.model_dump(), versions=[], capabilities=capabilities(spec))


def get_model(store: Resources, key: str) -> Model:
    with store.transaction() as db:
        row = db.execute("SELECT spec FROM models WHERE id=?", (key,)).fetchone()
        if not row:
            raise ResourceError(404)
        versions = db.execute(
            "SELECT metadata FROM trained WHERE model_id=? ORDER BY version", (key,)
        )
        spec = Spec.model_validate_json(row[0])
        return Model(
            **spec.model_dump(),
            capabilities=capabilities(spec),
            versions=[Trained.model_validate_json(v[0]) for v in versions],
        )


def get_job(store: Resources, key: str) -> Job:
    with store.transaction() as db:
        row = db.execute(
            """SELECT j.id,j.model_id,m.project_id,j.status,j.seed,j.created_at,j.error,t.version,t.artifact_id
            FROM jobs j JOIN models m ON m.id=j.model_id LEFT JOIN trained t ON j.id=t.job_id
            WHERE j.id=?""",
            (key,),
        ).fetchone()
        if not row:
            raise ResourceError(404)
        record = db.execute(
            "SELECT request,result FROM optimizations WHERE job_id=?", (key,)
        ).fetchone()
        if record:
            return Job(
                **row,
                operation="optimize",
                optimization=json.loads(record[0]),
                result=json.loads(record[1]) if record[1] else None,
            )
        return Job(**row)


def fail(store: Resources, key: str, code: str) -> None:
    with store.transaction(True) as db:
        db.execute(
            "UPDATE jobs SET status='failed',error=? WHERE id=? AND status IN ('queued','running')",
            (code, key),
        )


def run_worker(settings: dict, key: str) -> None:
    """Claim once. Commit weights and success together only if still running."""
    store = Resources(Settings(**settings))
    with store.transaction(True) as db:
        if not db.execute(
            "UPDATE jobs SET status='running' WHERE id=? AND status='queued'", (key,)
        ).rowcount:
            return
        request = db.execute("SELECT request FROM optimizations WHERE job_id=?", (key,)).fetchone()
        row = db.execute(
            "SELECT spec,seed FROM jobs j JOIN models m ON j.model_id=m.id WHERE j.id=?", (key,)
        ).fetchone()
    if request:
        try:
            body = Optimization.model_validate_json(request[0])
            result = optimization.execute(settings, body.model_id, body)
        except ResourceError:
            fail(store, key, "dataset_unavailable")
            return
        except Exception:
            fail(store, key, "optimization_failed")
            return
        with store.transaction(True) as db:
            if db.execute(
                "UPDATE jobs SET status='succeeded' WHERE id=? AND status='running'", (key,)
            ).rowcount:
                db.execute(
                    "UPDATE optimizations SET result=? WHERE job_id=?",
                    (result.model_dump_json(), key),
                )
        return
    spec = Spec.model_validate_json(row[0])
    seed = row[1]
    try:
        x, y = native.training_data(store, spec)
        env = native.environment()
        state, notes = native.train(spec, seed, x, y)
    except ResourceError:
        fail(store, key, "dataset_unavailable")
        return
    except ImportError:
        fail(store, key, "engine_unavailable")
        return
    except Exception:
        fail(store, key, "fit_or_restore_failed")
        return
    with store.transaction(True) as db:
        if not db.execute(
            "UPDATE jobs SET status='succeeded' WHERE id=? AND status='running'", (key,)
        ).rowcount:
            return
        version = db.execute(
            "SELECT COALESCE(MAX(version),0)+1 FROM trained WHERE model_id=?", (spec.id,)
        ).fetchone()[0]
        artifact = Trained(
            dataset_id=spec.dataset_id,
            dataset_version=spec.dataset_version,
            dataset_checksum=spec.dataset_checksum,
            descriptor_digest=spec.digest,
            method="variational_elbo_adam" if spec.type == BINARY else "exact_mll",
            iteration_budget=60 if spec.type == BINARY else 100,
            id=uuid4().hex,
            model_id=spec.id,
            project_id=spec.project_id,
            version=version,
            seed=seed,
            job_id=key,
            environment=env,
            warnings=notes,
            created_at=now(),
            size=len(state),
            checksum=sha256(state).hexdigest(),
        )
        db.execute(
            "INSERT INTO trained VALUES (?,?,?,?,?,?)",
            (spec.id, version, key, artifact.id, artifact.model_dump_json(), state),
        )


class Worker:
    """Bound pending work including cancelled jobs that have not returned yet."""

    def __init__(self, store: Resources) -> None:
        self.store = store
        self.slots = BoundedSemaphore(4)
        self.pool = ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("spawn")
        )

    def recover(self) -> None:
        with self.store.transaction(True) as db:
            db.execute(
                "UPDATE study_requests SET status='interrupted',error='server_restart' WHERE status IN ('queued','running')"
            )
            db.execute(
                "UPDATE jobs SET status='interrupted',error='server_restart' WHERE status IN ('queued','running')"
            )

    def enqueue(
        self, model_id: str, seed: int, request_key: str | None, request: Optimization | None = None
    ) -> Job:
        key = uuid4().hex
        payload = request.model_dump_json() if request else None
        digest = sha256((payload or f"fit:{model_id}:{seed}").encode()).hexdigest()
        acquired = False
        try:
            with self.store.transaction(True) as db:
                if not db.execute("SELECT id FROM models WHERE id=?", (model_id,)).fetchone():
                    raise ResourceError(404)
                if db.execute(
                    "SELECT 1 FROM study_requests WHERE request_key=?", (request_key,)
                ).fetchone():
                    raise ResourceError(409)
                previous = db.execute(
                    "SELECT id,digest FROM jobs WHERE request_key=?", (request_key,)
                ).fetchone()
                if previous:
                    if previous[1] != digest:
                        raise ResourceError(409)
                    key = previous[0]
                else:
                    if db.execute(
                        "SELECT id FROM jobs WHERE model_id=? AND status IN ('queued','running')",
                        (model_id,),
                    ).fetchone():
                        raise ResourceError(409)
                    acquired = self.slots.acquire(False)
                    if not acquired:
                        raise ResourceError(429)
                    db.execute(
                        "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,NULL)",
                        (key, model_id, request_key or key, digest, "queued", seed, now()),
                    )
                    if payload:
                        db.execute(
                            "INSERT INTO optimizations(job_id,request) VALUES (?,?)", (key, payload)
                        )
        except Exception:
            if acquired:
                self.slots.release()
            raise
        if acquired:
            self.submit(key, run_worker, fail)
        return get_job(self.store, key)

    def submit(self, key: str, run: Callable, on_failure: Callable) -> None:
        """Transfer ownership of one reserved slot to the spawn pool."""
        try:
            settings = self.store.settings.model_dump(exclude={"token"})
            future = self.pool.submit(run, settings, key)
        except RuntimeError:
            self.slots.release()
            on_failure(self.store, key, "worker_unavailable")
            raise ResourceError(503) from None

        def done(result: Future) -> None:
            self.slots.release()
            if result.cancelled() or result.exception():
                on_failure(self.store, key, "worker_failure")

        future.add_done_callback(done)

    def evaluate(self, key: str, body: Evaluation) -> Score:
        optimization.resolve(self.store, key, body)
        if not self.slots.acquire(False):
            raise ResourceError(429)
        try:
            settings = self.store.settings.model_dump(exclude={"token"})
            return self.pool.submit(optimization.execute, settings, key, body).result()
        except Exception:
            raise ResourceError(503) from None
        finally:
            self.slots.release()

    def predict(self, key: str, body: Predict) -> Regression | Classification:
        with self.store.transaction() as db:
            row = db.execute(
                """SELECT spec,metadata,state FROM trained t JOIN models m ON m.id=t.model_id
                WHERE m.id=? AND t.version=?""",
                (key, body.version),
            ).fetchone()
        if not row:
            raise ResourceError(404)
        spec = Spec.model_validate_json(row[0])
        trained = Trained.model_validate_json(row[1])
        if (body.observation_noise and spec.type == BINARY) or any(
            len(p) != len(spec.inputs) for p in body.points
        ):
            raise ResourceError(422)
        if not self.slots.acquire(False):
            raise ResourceError(429)
        try:
            x, y = native.training_data(self.store, spec)
            return self.pool.submit(native.predict, spec, trained, row[2], x, y, body).result()
        except ResourceError:
            raise
        except Exception:
            raise ResourceError(503) from None
        finally:
            self.slots.release()
