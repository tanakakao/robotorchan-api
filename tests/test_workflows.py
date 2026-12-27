"""Typed graph validation and real local HTTP workflows."""

from importlib.util import find_spec
from pathlib import Path
from runpy import run_path

import httpx
import pytest
from test_models import server
from test_operations import TWIN

from robotorchan_api import workflows
from robotorchan_api.client import APIError, Client
from robotorchan_api.datasets import ProjectInput
from robotorchan_api.maintenance import backup
from robotorchan_api.operation_contracts import Report
from robotorchan_api.queue import claim
from robotorchan_api.resources import Resources
from robotorchan_api.settings import Settings
from robotorchan_api.workflow_contracts import Graph


def connect(c: httpx.Client) -> Client:
    return Client(c.headers["Authorization"].split()[1], port=c.base_url.port, timeout=90)


@pytest.mark.skipif(find_spec("robotorchan") is None, reason="requires core")
def test_core_workflow(tmp_path: Path) -> None:
    prepare = run_path(str(Path(__file__).parents[1] / "examples/workflow.py"))["prepare"]
    with server(tmp_path) as c, connect(c) as client:
        graph = prepare(client)
        assert client.definition(graph.id) == graph
        with pytest.raises(APIError) as exc:
            client.start(graph.id, 2)
        assert exc.value.status == 409
        other = client.project(ProjectInput(name="other"))
        body = graph.model_dump(include={"nodes", "edges"})
        assert c.post(f"projects/{other.id}/workflows", json=body).status_code == 404
        body["nodes"][1]["points"] = [[1, 2]]
        assert c.post(f"projects/{graph.project_id}/workflows", json=body).status_code == 422
        run = client.start(graph.id, 1, request_key="repeat")
        assert client.start(graph.id, 1, request_key="repeat").id == run.id
        assert (
            c.post(
                f"models/{graph.nodes[0].model_id}/fit",
                json={"seed": 17},
                headers={"Idempotency-Key": "repeat"},
            ).status_code
            == 409
        )
        with pytest.raises(TimeoutError):
            client.wait(run.id, timeout=0.000001)
        result = client.wait(run.id)
        assert result.status == "succeeded", result
        fit = result.nodes["learn"]
        uq = result.nodes["moments"]
        report = Report.model_validate_json(client.artifact(uq.artifact_id))
        assert report.request.version == fit.version == 1
        assert report.request.model_id == fit.resource_id == graph.nodes[0].model_id
        assert client.job(fit.job_id).artifact_id == fit.artifact_id
        assert report.result.variance > 0
        cancelled = client.start(graph.id, 1)
        client.cancel(cancelled.id)
        stopped = client.wait(cancelled.id)
        assert stopped.status == "cancelled"
        assert stopped.nodes["moments"].job_id is None
    restored = tmp_path.with_name(tmp_path.name + "-restored")
    backup(tmp_path, restored)
    with server(restored) as c, connect(c) as client:
        assert client.run(run.id) == result
        assert client.job(uq.job_id).result == report.result
        prediction = c.post(
            f"models/{fit.resource_id}/predict", json={"points": [[0.5]], "version": fit.version}
        )
        assert prediction.raise_for_status().json()["version"] == fit.version
    # Simulate process loss after claim, before publication.
    store = Resources(Settings(data_dir=tmp_path))
    lost = workflows.start(store, graph.id, 1, None)
    child, table = claim(store)
    assert table == "jobs"
    assert workflows.lookup(store, lost.id).nodes["learn"].status == "running"
    with server(tmp_path) as c, connect(c) as client:
        failed = client.wait(lost.id)
        assert failed.status == "failed"
        assert failed.nodes["learn"].job_id == child
        assert failed.nodes["learn"].error == "server_restart"
        assert failed.nodes["moments"].status == "skipped"
        assert failed.nodes["moments"].job_id is None
        assert client.run(run.id) == result
        assert client.job(uq.job_id).result == report.result


def signals() -> dict:
    ports = ["training", "calibration", "evaluation"]
    return {
        "nodes": [{"operation": "anomaly.mad", "id": "mad", "alpha": 0.2}]
        + [
            TWIN | {"operation": "twin.rotor", "id": port, "seed": i}
            for i, port in enumerate(ports)
        ],
        "edges": [
            {"source": p, "output": "acceleration", "target": "mad", "input": p} for p in ports
        ],
    }


@pytest.mark.skipif(
    find_spec("robotorchan_twin") is None or find_spec("robotorchan_anomaly") is None,
    reason="requires Twin and anomaly",
)
def test_twin_workflow(tmp_path: Path) -> None:
    with server(tmp_path) as c, connect(c) as client:
        project = client.project(ProjectInput(name="monitor"))
        graph = client.register(project.id, Graph.model_validate(signals()))
        run = client.wait(client.start(graph.id, 1).id)
        assert run.status == "succeeded", run
        report = Report.model_validate_json(client.artifact(run.nodes["mad"].artifact_id))
        for name in ("training", "calibration", "evaluation"):
            ref = getattr(report.request, name)
            assert ref.dataset_id == run.nodes[name].resource_id
            assert ref.version == run.nodes[name].version == 1
        assert len(report.result.decision) == 32


def test_contracts(tmp_path: Path) -> None:
    with server(tmp_path) as c, connect(c) as client:
        project = client.project(ProjectInput(name="invalid"))
        path = f"projects/{project.id}/workflows"
        for change in (
            lambda g: g["edges"].pop(),
            lambda g: g["edges"].append(g["edges"][0]),
            lambda g: g["edges"][0].update(source="missing"),
            lambda g: g["edges"][0].update(source="mad"),
            lambda g: g["edges"][0].update(output="trained"),
            lambda g: g["nodes"][1].update(sampling_rate_hz=200),
            lambda g: g["nodes"][1].update(seed=1),
            lambda g: g["nodes"].append(g["nodes"][1]),
            lambda g: g["nodes"][1].update(operation="unknown"),
        ):
            body = signals()
            change(body)
            assert c.post(path, json=body).status_code == 422
        if find_spec("robotorchan_twin") is None:
            assert c.post(path, json=signals()).status_code == 503
        with pytest.raises(APIError) as exc:
            client.run("0" * 32)
        assert exc.value.status == 404 and exc.value.request_id
        with pytest.raises(ValueError):
            client.definition("../info")
        with pytest.raises(ValueError):
            client.wait("0" * 32, interval=-1)
        with Client("wrong", port=c.base_url.port) as invalid, pytest.raises(APIError) as auth:
            invalid.run("0" * 32)
        assert auth.value.status == 401
