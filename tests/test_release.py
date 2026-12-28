"""Release scenarios and extension contract checks."""

import asyncio
import json
from importlib.util import find_spec
from pathlib import Path
from threading import Event

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import Response
from test_models import server, wait
from test_operations import MPC

from robotorchan_api.datasets import ResourceError, Strict
from robotorchan_api.operation_contracts import describe
from robotorchan_api.operations import operation_router
from robotorchan_api.resources import Resources
from robotorchan_api.settings import Settings


def test_preview_contract(tmp_path: Path) -> None:
    """An isolated preview has schemas but never gets a job or a native handler."""

    class Config(Strict):
        threshold: float

    class Artifact(Strict):
        failure_probability: float

    preview = describe("reliability").model_copy(
        update={
            "id": "test.probability",
            "input_schema": Config.model_json_schema(),
            "output_schema": Artifact.model_json_schema(),
            "resource_types": ["test_curve"],
        }
    )
    store = Resources(Settings(data_dir=tmp_path))
    with pytest.raises(ValueError):
        operation_router(store, Event(), planned=(preview, preview))
    app = FastAPI()

    @app.exception_handler(ResourceError)
    def error(request: Request, exc: ResourceError) -> Response:
        return Response(status_code=exc.status)

    app.include_router(operation_router(store, Event(), planned=(preview,)))

    async def check() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost"
        ) as c:
            rows = (await c.get("/api/v1/catalog/operations")).raise_for_status().json()
            assert rows[-1] == preview.model_dump()
            response = await c.post("/api/v1/projects/p/operations/test.probability/runs", json=MPC)
            assert response.status_code == 503
            assert not store.database.exists()

    asyncio.run(check())


@pytest.mark.skipif(find_spec("robotorchan") is None, reason="requires pinned CPU core")
def test_material_restart(tmp_path: Path) -> None:
    """Bridge a real two-variable GP to a constrained Study across CLI lifetimes."""
    with server(tmp_path) as c:
        project = c.post("projects", json={"name": "materials"}).raise_for_status().json()["id"]
        base = f"projects/{project}/"
        meta = {
            "name": "loss",
            "columns": [{"name": "x"}, {"name": "z"}, {"name": "y", "role": "target"}],
        }
        csv = "x,z,y\n0,1,1\n1,0,1\n0.5,0.5,0.5\n1,1,2\n"
        data = (
            c.post(
                base + "datasets",
                files={"file": ("grid.csv", csv)},
                data={"metadata": json.dumps(meta)},
            )
            .raise_for_status()
            .json()
        )
        model = (
            c.post(
                base + "models",
                json={
                    "type": "SingleTaskGP",
                    "inputs": ["x", "z"],
                    "target": "y",
                    "dataset_id": data["id"],
                    "dataset_version": data["version"],
                },
            )
            .raise_for_status()
            .json()["id"]
        )
        job = c.post(f"models/{model}/fit", json={"seed": 17}).raise_for_status().json()
        fit = wait(c, job["id"])
        assert fit["status"] == "succeeded"
        study = (
            c.post(
                base + "studies",
                json={
                    "bounds": {"x": [0, 1], "z": [0, 1]},
                    "history_model_id": model,
                    "inequalities": [{"coefficients": {"x": 1, "z": 1}, "rhs": 0.5}],
                    "seed": 17,
                    "direction": "minimize",
                },
            )
            .raise_for_status()
            .json()
        )
        path = "studies/" + study["id"]
        ask = c.post(path + "/ask", json={"revision": 0}).raise_for_status().json()
        first = wait(c, ask["id"])
        assert first["status"] == "succeeded", first
        trial = first["result"]["trial"]
        params = trial["record"]["params"]
        assert sum(params.values()) >= 0.5 - 1e-6
        value = sum(v * v for v in params.values())
    with server(tmp_path) as c:
        assert c.get(path).json()["pending_trial_id"] == trial["id"]
        change = (
            c.post(path + "/tell", json={"trial_id": trial["id"], "revision": 1, "value": value})
            .raise_for_status()
            .json()
        )
        assert change["revision"] == 2
        history = c.get(path + "/history?revision=2").raise_for_status().json()
        assert history["plot"]["series"][1]["y"][-1] == min(0.5, value)
        plot = (
            c.post(
                f"models/{model}/visualizations",
                json={
                    "kind": "prediction",
                    "version": fit["version"],
                    "axes": [{"name": name, "lower": 0, "upper": 1} for name in ("x", "z")],
                    "resolution": 3,
                },
            )
            .raise_for_status()
            .json()
        )
        assert plot["plot"]["shape"] == [3, 3]
