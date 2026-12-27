"""Bearer-protected resource operations."""

from io import BytesIO
from pathlib import PureWindowsPath
from typing import Annotated
from zipfile import ZipFile, ZipInfo

from fastapi import APIRouter, Form, Query, Response, UploadFile

from .datasets import (
    Artifact,
    Dataset,
    Preview,
    Project,
    ProjectInput,
    ProjectPatch,
    ResourceError,
    Upload,
    parse,
)
from .ingress import validate_json
from .model_contracts import Spec, Trained
from .operation_contracts import Report, RunArtifact
from .outputs import Experiment, ExperimentOutput, read_output, trained_version
from .resources import Resources

Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=2**63 - 1)]
Revision = Annotated[int, Query(ge=1, le=2**63 - 1)]
OptionalRevision = Annotated[int | None, Query(ge=1, le=2**63 - 1)]
Metadata = Annotated[
    str, Form(description="JSON object with name, ordered columns and optional provenance")
]
CSV = {"content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}}


def upload(file: UploadFile, metadata: str) -> tuple[Upload, bytes]:
    """Reject path-like names even though storage always generates its own keys."""
    name = file.filename or ""
    if (
        not name.lower().endswith(".csv")
        or PureWindowsPath(name).name != name
        or any(c in name for c in "/\\:\x00")
    ):
        raise ResourceError(422)
    try:
        validate_json(metadata)
        body = Upload.model_validate_json(metadata)
    except (ValueError, RecursionError):
        raise ResourceError(422) from None
    return body, file.file.read()


def attachment(data: bytes) -> Response:
    return Response(
        data,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="dataset.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )


def resource_router(store: Resources) -> APIRouter:
    """Bind endpoints to the current application's store."""
    router = APIRouter(prefix="/api/v1", tags=["Resources"])

    @router.post("/projects", status_code=201)
    def create(body: ProjectInput) -> Project:
        return store.create(body)

    @router.get("/projects")
    def projects(limit: Limit = 50, offset: Offset = 0) -> list[Project]:
        return store.projects(limit, offset)

    @router.get("/projects/{project_id}")
    def project(project_id: str) -> Project:
        with store.transaction() as db:
            return store.project(db, project_id)

    @router.patch("/projects/{project_id}")
    def patch(project_id: str, body: ProjectPatch) -> Project:
        return store.change(project_id, body.version, body)

    @router.delete("/projects/{project_id}", status_code=204)
    def delete_project(project_id: str, version: Revision) -> Response:
        store.change(project_id, version)
        return Response(status_code=204)

    @router.get("/projects/{project_id}/datasets")
    def datasets(project_id: str, limit: Limit = 50, offset: Offset = 0) -> list[Dataset]:
        return store.datasets(project_id, limit, offset)

    @router.post("/projects/{project_id}/datasets", status_code=201)
    def register(project_id: str, file: UploadFile, metadata: Metadata) -> Dataset:
        return store.save(project_id, *upload(file, metadata))

    @router.post("/projects/{project_id}/datasets/{dataset_id}/versions", status_code=201)
    def revise(
        project_id: str, dataset_id: str, version: Revision, file: UploadFile, metadata: Metadata
    ) -> Dataset:
        return store.save(project_id, *upload(file, metadata), key=dataset_id, expected=version)

    @router.get("/datasets/{dataset_id}")
    def dataset(dataset_id: str, version: OptionalRevision = None) -> Dataset:
        with store.transaction() as db:
            return store.lookup(db, dataset_id, version)

    @router.delete("/datasets/{dataset_id}", status_code=204)
    def delete_dataset(dataset_id: str, version: Revision) -> Response:
        """Delete the entire dataset history if the latest version matches."""
        store.delete(dataset_id, version)
        return Response(status_code=204)

    @router.get("/datasets/{dataset_id}/preview")
    def preview(
        dataset_id: str, version: OptionalRevision = None, limit: Limit = 20, offset: Offset = 0
    ) -> Preview:
        item, data = store.read(dataset_id, version)
        rows = parse(data, item.columns, store.settings)
        return Preview(
            version=item.version,
            columns=item.columns,
            total=len(rows),
            offset=offset,
            rows=rows[offset : offset + limit],
        )

    @router.get("/datasets/{dataset_id}/export", response_class=Response, responses={200: CSV})
    def export(dataset_id: str, version: OptionalRevision = None) -> Response:
        return attachment(store.read(dataset_id, version)[1])

    @router.get("/artifacts/{artifact_id}")
    def artifact(artifact_id: str) -> Artifact | Trained | RunArtifact:
        with store.transaction() as db:
            row = db.execute(
                "SELECT model_id,version FROM trained WHERE artifact_id=?", (artifact_id,)
            ).fetchone()
            if row:
                return trained_version(db, *row)[1]
            run = db.execute(
                "SELECT project_id FROM runs WHERE id=? AND status='succeeded'", (artifact_id,)
            ).fetchone()
            if run:
                checksum, data = read_output(db, artifact_id)
                return RunArtifact(
                    id=artifact_id, project_id=run[0], size=len(data), checksum=checksum
                )
            return store.lookup(db, artifact_id, artifact=True).artifact()

    @router.get(
        "/artifacts/{artifact_id}/content",
        response_class=Response,
        responses={
            200: {
                "content": {
                    **CSV["content"],
                    "application/json": {"schema": {"type": "object"}},
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
                }
            }
        },
    )
    def content(artifact_id: str) -> Response:
        with store.transaction() as db:
            row = db.execute(
                "SELECT model_id,version FROM trained WHERE artifact_id=?", (artifact_id,)
            ).fetchone()
            if row:
                _, artifact, state = trained_version(db, *row)
                return Response(
                    state,
                    media_type=artifact.media_type,
                    headers={"Content-Disposition": 'attachment; filename="state.npz"'},
                )
            if db.execute(
                "SELECT 1 FROM runs WHERE id=? AND status='succeeded'", (artifact_id,)
            ).fetchone():
                return Response(
                    read_output(db, artifact_id)[1],
                    media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="operation.json"'},
                )
        return attachment(store.read(artifact_id, artifact=True)[1])

    @router.get("/projects/{project_id}/models")
    def models(project_id: str, limit: Limit = 50, offset: Offset = 0) -> list[Spec]:
        with store.transaction() as db:
            store.project(db, project_id)
            return [
                Spec.model_validate_json(r[0])
                for r in db.execute(
                    "SELECT spec FROM models WHERE project_id=? ORDER BY rowid DESC LIMIT ? OFFSET ?",
                    (project_id, limit, offset),
                )
            ]

    @router.delete("/models/{model_id}", status_code=204)
    def remove_unused(model_id: str) -> Response:
        """Only registrations with no execution or Study references can be retired."""
        with store.transaction(True) as db:
            if db.execute(
                "SELECT 1 FROM studies WHERE json_extract(snapshot,'$.study.spec.history_model_id')=?",
                (model_id,),
            ).fetchone():
                raise ResourceError(409)
            if not db.execute("DELETE FROM models WHERE id=?", (model_id,)).rowcount:
                raise ResourceError(404)
        return Response(status_code=204)

    @router.get("/projects/{project_id}/experiments")
    def experiments(project_id: str, limit: Limit = 50, offset: Offset = 0) -> list[Experiment]:
        with store.transaction() as db:
            store.project(db, project_id)
            return [
                Experiment(**r)
                for r in db.execute(
                    """SELECT h.id,project_id,resource_id,operation,created_at,status,error,checksum
              FROM experiment_history h LEFT JOIN outputs o ON o.id=h.id
              WHERE project_id=? ORDER BY created_at DESC,h.id LIMIT ? OFFSET ?""",
                    (project_id, limit, offset),
                )
            ]

    @router.get(
        "/experiments/{experiment_id}/export",
        response_model=ExperimentOutput | Report,
    )
    def experiment(experiment_id: str) -> Response:
        with store.transaction() as db:
            checksum, data = read_output(db, experiment_id)
        return Response(
            data,
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="experiment.json"',
                "ETag": f'"{checksum}"',
            },
        )

    @router.get(
        "/models/{model_id}/export",
        response_class=Response,
        responses={
            200: {
                "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}
            }
        },
    )
    def bundle(model_id: str, version: Revision) -> Response:
        """Export one checked training snapshot using fixed archive member names."""
        with store.transaction() as db:
            spec, trained, state = trained_version(db, model_id, version)
            _, record = read_output(db, trained.job_id)
        dataset, csv = store.read(spec.dataset_id, spec.dataset_version)
        if dataset.checksum != trained.dataset_checksum or dataset.project_id != trained.project_id:
            raise ResourceError(503)
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            for name, data in (
                ("experiment.json", record),
                ("dataset.json", dataset.model_dump_json().encode()),
                ("training.csv", csv),
                ("state.npz", state),
            ):
                archive.writestr(ZipInfo(name), data)
        return Response(
            buffer.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="model.zip"'},
        )

    return router
