"""Immutable, self-contained JSON records and version-bound state verification."""

import json
import sqlite3
from hashlib import sha256
from importlib.metadata import version
from typing import Literal

from .datasets import Dataset, ResourceError, Strict
from .model_contracts import Spec, Trained
from .operation_contracts import OperationId
from .optimization_contracts import Candidates, Optimization
from .queue import Status
from .resources import Resources
from .study_native import Change, StudyInput


class Event(Strict):
    id: str
    project_id: str
    resource_id: str
    operation: Literal["fit", "optimize", "ask", "tell"] | OperationId
    created_at: str
    status: Status
    error: str | None


class Experiment(Event):
    checksum: str | None


class Published(Event):
    digest: str
    status: Literal["succeeded"]


class Runtime(Strict):
    revision: str
    api: str
    python: str
    system: str
    machine: str
    packages: dict[str, str | None]


class ModelInputs(Strict):
    model: Spec
    dataset: Dataset
    seed: int
    optimization: Optimization | None


class StudyInputs(Strict):
    spec: StudyInput
    descriptor: dict
    configuration_digest: str
    revision: int
    dataset_checksum: str | None


class ExperimentOutput(Strict):
    """Version-one export, independent of subsequent model or Study updates."""

    schema_version: Literal[1]
    experiment: Published
    runtime: Runtime | None
    inputs: ModelInputs | StudyInputs
    output: Trained | Candidates | Change


def capture(db: sqlite3.Connection, key: str, legacy: bool = False) -> None:
    """Freeze the successful result and its inputs within the publication transaction."""
    record = dict(
        db.execute(
            "SELECT * FROM experiment_history WHERE id=? AND status='succeeded'", (key,)
        ).fetchone()
    )
    runtime = None
    if not legacy:
        from robotorchan.reproducibility import environment_provenance

        from .model_native import environment

        runtime = environment_provenance() | {
            "revision": environment()["revision"],
            "api": version("robotorchan-api"),
        }
    if record["operation"] in ("fit", "optimize"):
        spec, seed, request, metadata, result = db.execute(
            """
            SELECT m.spec,j.seed,o.request,t.metadata,o.result FROM jobs j
            JOIN models m ON m.id=j.model_id LEFT JOIN trained t ON t.job_id=j.id
            LEFT JOIN optimizations o ON o.job_id=j.id WHERE j.id=?""",
            (key,),
        ).fetchone()
        model = json.loads(spec)
        dataset = Resources.lookup(db, model["dataset_id"], model["dataset_version"])
        inputs = {
            "model": model,
            "dataset": dataset.model_dump(mode="json"),
            "seed": seed,
            "optimization": json.loads(request) if request else None,
        }
        output = json.loads(result if request else metadata)
    else:
        snapshot, revision, result = db.execute(
            """SELECT s.snapshot,r.revision,r.result FROM study_requests r
          JOIN studies s ON s.id=r.study_id WHERE r.id=?""",
            (key,),
        ).fetchone()
        study = json.loads(snapshot)["study"]
        inputs = {
            "spec": study["spec"],
            "descriptor": study["descriptor"],
            "configuration_digest": study["configuration_digest"],
            "revision": revision,
            "dataset_checksum": study.get("dataset_checksum"),
        }
        output = json.loads(result)
    data = json.dumps(
        {
            "schema_version": 1,
            "experiment": record,
            "runtime": runtime,
            "inputs": inputs,
            "output": output,
        },
        separators=(",", ":"),
        allow_nan=False,
    ).encode()
    ExperimentOutput.model_validate_json(data)
    db.execute("INSERT INTO outputs VALUES (?,?,?)", (key, sha256(data).hexdigest(), data))


def read_output(db: sqlite3.Connection, key: str) -> tuple[str, bytes]:
    row = db.execute("SELECT checksum,payload FROM outputs WHERE id=?", (key,)).fetchone()
    if not row:
        raise ResourceError(404)
    if sha256(row[1]).hexdigest() != row[0]:
        raise ResourceError(503)
    return row[0], row[1]


def trained_version(db: sqlite3.Connection, key: str, revision: int) -> tuple[Spec, Trained, bytes]:
    """Bind the blob to the published job, training columns and immutable dataset."""
    row = db.execute(
        """SELECT m.spec,t.metadata,t.state,t.job_id,t.artifact_id,m.project_id,
        m.dataset_id,m.dataset_version,j.seed,j.model_id,j.status
        FROM trained t JOIN models m ON m.id=t.model_id JOIN jobs j ON j.id=t.job_id
        WHERE t.model_id=? AND t.version=?""",
        (key, revision),
    ).fetchone()
    if not row:
        raise ResourceError(404)
    try:
        spec = Spec.model_validate_json(row[0])
        trained = Trained.model_validate_json(row[1])
        item = Resources.lookup(db, spec.dataset_id, spec.dataset_version)
        columns = {c.name: c for c in item.columns}
        frozen = json.loads(read_output(db, row[3])[1])
        valid = (
            spec.id == trained.model_id == key == row[9]
            and trained.version == revision
            and trained.job_id == row[3]
            and trained.id == row[4]
            and row[10] == "succeeded"
            and trained.project_id == spec.project_id == row[5] == item.project_id
            and trained.dataset_id == spec.dataset_id == row[6] == item.id
            and trained.dataset_version == spec.dataset_version == row[7] == item.version
            and spec.dataset_checksum == trained.dataset_checksum == item.checksum
            and spec.columns == [columns[name] for name in [*spec.inputs, spec.target]]
            and spec.digest == trained.descriptor_digest
            and spec.type == spec.descriptor["type"]
            and trained.seed == row[8]
            and trained.size == len(row[2])
            and trained.checksum == sha256(row[2]).hexdigest()
            and frozen["inputs"]["model"] == json.loads(row[0])
            and frozen["inputs"]["dataset"] == item.model_dump(mode="json")
            and frozen["output"] == json.loads(row[1])
        )
    except (ResourceError, ValueError, KeyError, TypeError):
        raise ResourceError(503) from None
    if not valid:
        raise ResourceError(503)
    return spec, trained, row[2]
