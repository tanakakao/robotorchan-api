"""Real external adapters via the CLI, including optional-dependency boundaries."""

import json
from hashlib import sha256
from importlib.util import find_spec
from pathlib import Path

import httpx
import pytest
from test_models import server, wait

from robotorchan_api.operation_contracts import describe

MPC = {"plant": "integrator", "initial": 1.0, "horizon": 1, "steps": 3, "input_limit": 1.0}
TWIN = {
    "rpm": 1800,
    "sampling_rate_hz": 5000,
    "samples": 32,
    "frequency_hz": 43,
    "seed": 7,
    "noise_std": 0.01,
}


def run(c: httpx.Client, base: str, key: str, body: dict) -> dict:
    url = base + "operations/" + key + "/runs"
    headers = {"Idempotency-Key": "run-" + key}
    response = c.post(url, json=body, headers=headers)
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    assert response.headers["Location"] == f"/api/v1/jobs/{job_id}"
    assert c.post(url, json=body, headers=headers).json()["id"] == job_id
    job = wait(c, job_id)
    assert job["status"] == "succeeded", job
    assert job["operation"] == key
    assert c.post(f"jobs/{job_id}/cancel").status_code == 409
    meta = c.get(f"artifacts/{job_id}").raise_for_status().json()
    data = c.get(f"artifacts/{job_id}/content").raise_for_status()
    assert meta["checksum"] == sha256(data.content).hexdigest()
    assert c.get(f"experiments/{job_id}/export").content == data.content
    assert data.json()["runtime"]["revision"] == describe(key).revision
    assert data.json()["result"] == job["result"]
    return job


def test_catalog_operations(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        assert (
            c.get("catalog/operations", headers={"Authorization": "Bearer invalid"}).status_code
            == 401
        )
        items = c.get("catalog/operations").raise_for_status().json()
        assert len(items) == 6 and items[-1]["status"] == "planned"
        assert all(i["input_schema"] and i["output_schema"] for i in items[:-1])
        base = (
            "projects/" + c.post("projects", json={"name": "catalog"}).json()["id"] + "/operations/"
        )
        assert c.post(base + "unknown/runs", json=MPC).status_code == 404
        assert c.post(base + "reliability/runs", json=MPC).status_code == 503
        assert c.post(base + "mpc.simulate/runs", json=MPC | {"steps": 65}).status_code == 422
        assert (
            c.post(base + "mpc.simulate/runs", json=MPC | {"url": "http://example.org"}).status_code
            == 422
        )
        assert (
            c.post(base + "twin.rotor/runs", json=TWIN | {"frequency_hz": 2500}).status_code == 422
        )
        assert c.post(base + "twin.rotor/runs", json=MPC).status_code == 422
        if find_spec("robotorchan_mpc") is None:
            assert c.post(base + "mpc.simulate/runs", json=MPC).status_code == 503


@pytest.mark.skipif(find_spec("robotorchan_mpc") is None, reason="requires MPC extra")
def test_simulation(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        base = "projects/" + c.post("projects", json={"name": "mpc"}).json()["id"] + "/"
        job = run(c, base, "mpc.simulate", MPC)
        assert job["result"]["states"] == pytest.approx([1, 0.5, 0.25, 0.125], abs=1e-6)
        assert job["result"]["actions"] == pytest.approx([-0.5, -0.25, -0.125], abs=1e-6)
        assert (
            c.post(
                base + "operations/mpc.simulate/runs",
                json=MPC | {"steps": 5},
                headers={"Idempotency-Key": "run-mpc.simulate"},
            ).status_code
            == 409
        )
    with server(tmp_path) as c:
        assert c.get(f"jobs/{job['id']}").json() == job
        assert c.get(base + "experiments").json()[0]["operation"] == "mpc.simulate"


@pytest.mark.skipif(find_spec("robotorchan_anomaly") is None, reason="requires anomaly extra")
def test_monitoring(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        base = "projects/" + c.post("projects", json={"name": "monitor"}).json()["id"] + "/"
        refs = []
        for values in ([-1, 0, 1], [-2, -1, 0, 1, 2], [0, 10]):
            csv = "x\n" + "".join(f"{v}\n" for v in values)
            dataset = (
                c.post(
                    base + "datasets",
                    files={"file": ("x.csv", csv)},
                    data={
                        "metadata": json.dumps(
                            {"name": "s", "columns": [{"name": "x", "unit": "m"}]}
                        )
                    },
                )
                .raise_for_status()
                .json()
            )
            refs.append({"dataset_id": dataset["id"], "version": 1})
        request = {
            "training": refs[0],
            "calibration": refs[1],
            "evaluation": refs[2],
            "alpha": 0.2,
            "features": ["x"],
        }
        path = "operations/anomaly.mad/runs"
        other = c.post("projects", json={"name": "other"}).json()["id"]
        assert c.post(f"projects/{other}/" + path, json=request).status_code == 404
        assert c.post(base + path, json=request | {"evaluation": refs[1]}).status_code == 422
        result = run(c, base, "anomaly.mad", request)["result"]
        assert result["decision"] == ["normal", "alert"]
        assert result["p_value"] == pytest.approx([1, 1 / 6])
        assert c.delete(f"datasets/{refs[0]['dataset_id']}?version=1").status_code == 409


@pytest.mark.skipif(find_spec("robotorchan_twin") is None, reason="requires twin extra")
def test_sensor(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        base = "projects/" + c.post("projects", json={"name": "rotor"}).json()["id"] + "/"
        result = run(c, base, "twin.rotor", TWIN)["result"]
        dataset = c.get("datasets/" + result["dataset_id"]).raise_for_status().json()
        assert dataset["shape"] == [32, 2]
        assert dataset["columns"][1]["unit"] == result["unit"]
        csv = (
            c.get(f"artifacts/{result['artifact_id']}/content").raise_for_status().text.splitlines()
        )
        assert len(csv) == 33 and float(csv[-1].split(",")[0]) == pytest.approx(31 / 5000)
        import numpy as np
        from robotorchan_twin import (
            Sensor,
            create_equipment,
            harmonic_force,
            measure,
            time_response,
        )

        machine = create_equipment()
        times = np.arange(32) / 5000
        load = harmonic_force(machine, times, node=2, direction="x", frequency_hz=43)
        observed = measure(
            machine,
            time_response(machine, 1800, times, load),
            [Sensor("x", node=0, noise_std=0.01)],
            seed=7,
        )["x"]
        np.testing.assert_allclose(
            [float(row.split(",")[1]) for row in csv[1:]],
            observed.values[:, 0],
            rtol=1e-7,
            atol=1e-10,
        )
        assert c.delete(f"datasets/{result['dataset_id']}?version=1").status_code == 409


@pytest.mark.skipif(find_spec("robotorchan") is None, reason="requires pinned core")
def test_regression_operations(tmp_path: Path) -> None:
    import torch
    from robotorchan.models import get_model_constructor
    from robotorchan.sensitivity import local_sensitivity
    from robotorchan.uq import propagate_uncertainty

    with server(tmp_path) as c:
        base = "projects/" + c.post("projects", json={"name": "scenarios"}).json()["id"] + "/"
        csv = "x,y\n0,0\n1,1\n2,4\n3,9\n"
        meta = {"name": "curve", "columns": [{"name": "x"}, {"name": "y", "role": "target"}]}
        dataset = (
            c.post(
                base + "datasets",
                files={"file": ("x.csv", csv)},
                data={"metadata": json.dumps(meta)},
            )
            .raise_for_status()
            .json()["id"]
        )
        spec = {
            "dataset_id": dataset,
            "dataset_version": 1,
            "type": "SingleTaskGP",
            "inputs": ["x"],
            "target": "y",
        }
        model = c.post(base + "models", json=spec).raise_for_status().json()["id"]
        path = f"models/{model}/fit"
        fit = c.post(path, json={"seed": 17}).raise_for_status().json()
        assert wait(c, fit["id"])["status"] == "succeeded"
        body = {"model_id": model, "version": 1, "points": [[0.5], [1.5], [2.5]]}
        assert (
            c.post(
                base + "operations/uq.propagate/runs", json=body | {"points": [[1, 2]]}
            ).status_code
            == 422
        )
        moments = run(c, base, "uq.propagate", body)["result"]
        assert (
            c.post(path, json={}, headers={"Idempotency-Key": "run-uq.propagate"}).status_code
            == 409
        )
        gradient = run(c, base, "sensitivity.local", body)["result"]
        torch.set_num_threads(1)
        torch.manual_seed(17)
        x = torch.arange(4, dtype=torch.float64).unsqueeze(1)
        direct = get_model_constructor("SingleTaskGP")(train_X=x, train_Y=x.square())
        direct.fit(optimizer_kwargs={"options": {"maxiter": 100}})
        direct.eval()
        points = x.new_tensor(body["points"])
        expected = propagate_uncertainty(direct, points, include_model_uncertainty=True)
        for name, value in moments.items():
            assert value == pytest.approx(getattr(expected, name).item(), rel=1e-5, abs=1e-7)
        torch.testing.assert_close(
            x.new_tensor(gradient["gradients"]),
            local_sensitivity(direct, points),
            rtol=1e-5,
            atol=1e-7,
        )


def test_incompatible_distribution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise real package metadata lookup with an incompatible local version."""
    package = tmp_path / "robotorchan_anomaly-9.0.dist-info"
    package.mkdir()
    (package / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: robotorchan-anomaly\nVersion: 9.0\n", encoding="utf8"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    item = describe("anomaly.mad")
    assert not item.available and item.status == "incompatible"
