"""Independent CLI coverage for joint scores and bounded native optimization."""

import json
import math
from importlib.util import find_spec
from pathlib import Path

import pytest
from test_models import server, wait

DESIGNS = [[i / 7, (i % 2 + 1) / 2] for i in range(8)]
EXPLORATION = {"type": "PosteriorStandardDeviation"}
BO = {"type": "qLogExpectedImprovement", "direction": "minimize", "best_f": 0.1}
BOUNDS = [[0.0, 0.0], [1.0, 1.0]]


def test_optimization_contract(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        url = "projects/missing/optimizations"
        base = {"model_id": "missing", "version": 1, "acquisition": BO, "bounds": BOUNDS}
        for change in [
            {"q": 0},
            {"q": 5},
            {"bounds": [[0.0], [0.0]]},
            {"bounds": [[0.0], [1.0, 2.0]]},
            {"acquisition": {"type": "unknown"}},
            {"acquisition": {**BO, "direction": "wrong"}},
            {"inequality": {"coefficients": [1.0, 0.0], "rhs": 2.0}},
            {"integer_dim": 2},
            {"raw_samples": 100000},
            {"integer_dim": 1, "q": 2},
            {"bounds": [[0.0, 0.0], [1.0, 1.2]], "integer_dim": 1},
            {"acquisition": {"type": "qLogExpectedHypervolumeImprovement", "ref_point": [0.0]}},
        ]:
            assert c.post(url, json={**base, **change}).status_code == 422
        assert c.post(url, json=base).status_code == 404
        del c.headers["Authorization"]
        assert c.post(url, json=base).status_code == 401
        assert (
            c.post(
                "models/missing/acquisitions/evaluate",
                json={"acquisition": BO, "points": [[1.0]], "version": 1},
            ).status_code
            == 401
        )


@pytest.mark.skipif(find_spec("robotorchan") is None, reason="requires the pinned CPU engine")
def test_native_optimizations(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        project = c.post("projects", json={"name": "experiment"}).raise_for_status().json()["id"]
        base = f"projects/{project}/"
        csv = "x,s,y,z\n" + "".join(
            f"{x},{s},{x * x + 0.2 * s},{1 - x + 0.1 * s}\n" for x, s in DESIGNS
        )
        meta = {
            "name": "observations",
            "columns": [
                {"name": "x"},
                {"name": "s"},
                {"name": "y", "role": "target"},
                {"name": "z", "role": "target"},
            ],
        }
        dataset = (
            c.post(
                base + "datasets",
                files={"file": ("experiment.csv", csv)},
                data={"metadata": json.dumps(meta)},
            )
            .raise_for_status()
            .json()["id"]
        )
        ids = []
        for model, target in [
            ("SingleTaskGP", "y"),
            ("SingleTaskGP", "z"),
            ("SingleTaskMultiFidelityGP", "y"),
        ]:
            body = {
                "dataset_id": dataset,
                "dataset_version": 1,
                "inputs": ["x", "s"],
                "target": target,
                "type": model,
            }
            key = c.post(base + "models", json=body).raise_for_status().json()["id"]
            job = c.post(f"models/{key}/fit", json={"seed": 17}).raise_for_status().json()
            done = wait(c, job["id"])
            assert done["status"] == "succeeded", done
            ids.append(key)
        first, second, mf = ids
        mf_path = f"models/{mf}/predict"
        mf_input = {"version": 1, "points": [[0.25, 1.0]]}
        baseline = c.post(mf_path, json=mf_input).raise_for_status().json()
        slice_body = {
            "kind": "prediction",
            "version": 1,
            "axes": [{"name": "x", "lower": 0, "upper": 0.5}],
            "fixed": {"s": 1},
            "resolution": 3,
        }
        slice_url = f"models/{mf}/visualizations"
        curve = c.post(slice_url, json=slice_body).raise_for_status().json()
        assert curve["plot"]["series"][0]["y"][1] == pytest.approx(baseline["mean"][0][0])
        assert c.post(slice_url, json=slice_body | {"fixed": {"s": 2}}).status_code == 422
        ref = {"model_id": second, "version": 1}
        mo = {"type": "qLogExpectedHypervolumeImprovement", "second": ref, "ref_point": [0.0, 0.0]}
        fidelity = {
            "type": "qMultiFidelityLowerBoundMaxValueEntropy",
            "candidate_set": DESIGNS,
            "fixed_cost": 0.1,
            "fidelity_weight": 1.0,
            "direction": "maximize",
        }
        cases = [
            (first, BO, {"q": 2, "inequality": {"coefficients": [1.0, 1.0], "rhs": 0.4}}),
            (
                first,
                {**BO, "direction": "maximize", "best_f": 0.8, "outcome": {**ref, "upper": 0.8}},
                {},
            ),
            (first, mo, {}),
            (first, EXPLORATION, {}),
            (first, EXPLORATION, {"integer_dim": 1}),
            (first, {"type": "qNegIntegratedPosteriorVariance", "mc_points": DESIGNS}, {"q": 2}),
            (mf, fidelity, {}),
        ]
        for index, (key, acq, options) in enumerate(cases):
            body = {"model_id": key, "version": 1, "acquisition": acq, "bounds": BOUNDS, **options}
            headers = {"Idempotency-Key": f"case-{index}"}
            response = c.post(base + "optimizations", json=body, headers=headers)
            assert response.status_code == 202, response.text
            location = response.headers["location"]
            job = wait(c, response.json()["id"])
            assert job["operation"] == "optimize" and job["status"] == "succeeded", job
            assert (
                c.post(base + "optimizations", json=body, headers=headers).json()["id"] == job["id"]
            )
            assert (
                c.post(
                    base + "optimizations", json={**body, "seed": 5}, headers=headers
                ).status_code
                == 409
            )
            result = job["result"]
            exported = c.get(f"experiments/{job['id']}/export").raise_for_status().json()
            assert (
                exported["output"] == result
                and exported["inputs"]["optimization"] == job["optimization"]
            )
            points = result["candidates"]
            assert len(points) == options.get("q", 1)
            for x, s in points:
                assert 0 <= x <= 1 and 0 <= s <= 1
                if "inequality" in options:
                    assert x + s >= 0.4 - 1e-6
                if "integer_dim" in options:
                    assert s in (0.0, 1.0)
            value = (
                c.post(
                    f"models/{key}/acquisitions/evaluate",
                    json={"version": 1, "acquisition": acq, "points": points},
                )
                .raise_for_status()
                .json()["value"]
            )
            assert math.isfinite(value) and value == pytest.approx(
                result["value"], rel=1e-5, abs=1e-7
            )
            if index == 0:
                assert value == pytest.approx(native_minimization(points), rel=1e-5, abs=1e-7)
            if acq == EXPLORATION:
                variance = (
                    c.post(f"models/{key}/predict", json={"version": 1, "points": points})
                    .raise_for_status()
                    .json()["variance"]
                )
                assert value == pytest.approx(math.sqrt(variance[0][0]), rel=1e-6)
        for change in (
            {"model_id": first},
            {"bounds": [[0.0], [1.0]]},
            {"q": 2},
            {"bounds": [[0.0, 0.0], [1.0, 0.8]]},
        ):
            assert c.post(base + "optimizations", json={**body, **change}).status_code == 422
        assert c.post("projects/other/optimizations", json=body).status_code == 404
        assert c.post(base + "optimizations", json={**body, "version": 99}).status_code == 404
    with server(tmp_path) as c:
        assert c.post(mf_path, json=mf_input).raise_for_status().json() == baseline
        assert c.get(location.removeprefix("/api/v1/")).raise_for_status().json() == job


def native_minimization(points: list[list[float]]) -> float:
    """Compare the joint score against a direct BoTorch call after independent fitting."""
    import torch
    from botorch.acquisition.logei import qLogExpectedImprovement
    from botorch.acquisition.objective import LinearMCObjective
    from botorch.sampling.normal import SobolQMCNormalSampler
    from robotorchan.models import get_model_constructor

    torch.set_num_threads(1)
    torch.manual_seed(17)
    x = torch.tensor(DESIGNS, dtype=torch.float64)
    y = torch.tensor([[a * a + 0.2 * b] for a, b in DESIGNS], dtype=torch.float64)
    model = get_model_constructor("SingleTaskGP")(train_X=x, train_Y=y)
    model.fit(optimizer_kwargs={"options": {"maxiter": 100}})
    model.eval()
    acquisition = qLogExpectedImprovement(
        model=model,
        best_f=-0.1,
        sampler=SobolQMCNormalSampler(sample_shape=torch.Size([64]), seed=0),
        objective=LinearMCObjective(weights=x.new_tensor([-1.0])),
    )
    with torch.no_grad():
        return acquisition(x.new_tensor([points])).item()
