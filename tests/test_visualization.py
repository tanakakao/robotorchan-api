"""Compare visualization data to predictions and scores over independent HTTP."""

import json
from importlib.util import find_spec
from pathlib import Path

import httpx
import pytest
from test_models import server, wait

X = {"name": "x", "lower": 0, "upper": 1}
S = {"name": "s", "lower": 0, "upper": 1}
CURVE = {"version": 1, "axes": [X], "fixed": {"s": 0.5}, "step": 0.25}
SURFACE = {"version": 1, "axes": [S, X], "resolution": 3}
PARETO = {
    "version": 1,
    "objectives": [
        {"name": "y", "direction": "maximize"},
        {"name": "cost", "direction": "minimize"},
    ],
    "constraint": {"name": "limit", "upper": 0},
    "reference_point": [0, 5],
}


def upload(c: httpx.Client, base: str, count: int = 1) -> str:
    csv = (
        "x,s,y,cost,limit,label\n"
        + "0,0,1,3,-1,0\n0.25,1,2,2,0,0\n0.6,0,4,1,1,1\n1,1,3,4,-1,1\n" * count
    )
    meta = {
        "name": "beam",
        "columns": [
            {"name": "x", "unit": "m"},
            {"name": "s"},
            {"name": "y", "role": "target", "unit": "N"},
            {"name": "cost", "role": "target"},
            {"name": "limit", "role": "constraint"},
            {"name": "label", "role": "target", "dtype": "int64"},
        ],
    }
    return (
        c.post(
            base + "datasets",
            files={"file": ("sample.csv", csv)},
            data={"metadata": json.dumps(meta)},
        )
        .raise_for_status()
        .json()["id"]
    )


def test_plot_limits(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        url = "models/missing/visualizations"
        body = CURVE | {"kind": "prediction"}
        assert (
            c.post(url, json=body, headers={"Authorization": "Bearer invalid"}).status_code == 401
        )
        assert c.post(url, json=body).status_code == 404
        for change in (
            {"step": 0},
            {"step": 0.000001},
            {"resolution": 5},
            {"axes": [X, X]},
            {"axes": [X | {"upper": 0}]},
            {"fixed": {"x": 1}},
            {"axes": [S, X], "step": None, "fixed": {}, "resolution": 33},
            {"kind": "probability", "class_index": 1},
            {"kind": "parity"},
        ):
            assert c.post(url, json=body | change).status_code == 422
        base = "projects/" + c.post("projects", json={"name": "limits"}).json()["id"] + "/"
        small = "datasets/" + upload(c, base) + "/pareto"
        large = "datasets/" + upload(c, base, 33) + "/pareto"
        assert c.post(large, json=PARETO).status_code == 413
        assert c.post(small, json=PARETO | {"version": 2}).status_code == 404
        assert (
            c.post(small, json=PARETO | {"constraint": {"name": "x", "upper": 0}}).status_code
            == 422
        )
        if find_spec("robotorchan") is None:
            assert c.post(small, json=PARETO).status_code == 503


@pytest.mark.skipif(find_spec("robotorchan") is None, reason="requires pinned CPU engine")
def test_plot_values(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        base = "projects/" + c.post("projects", json={"name": "plots"}).json()["id"] + "/"
        key = upload(c, base)
        front = c.post(f"datasets/{key}/pareto", json=PARETO).raise_for_status().json()
        by_name = {s["name"]: s for s in front["plot"]["series"]}
        assert by_name["Pareto front"]["x"] == [2, 3]
        assert by_name["Infeasible"]["x"] == [4]
        assert front["hypervolume"]["series"][0]["y"] == [2, 6, 6, 7]
        for binary in (False, True):
            model = {
                "type": "BinarySingleTaskGPClassifier" if binary else "SingleTaskGP",
                "dataset_id": key,
                "dataset_version": 1,
                "inputs": ["x", "s"],
                "target": "label" if binary else "y",
            }
            path = "models/" + c.post(base + "models", json=model).raise_for_status().json()["id"]
            job = wait(c, c.post(path + "/fit", json={"seed": 17}).json()["id"])
            assert job["status"] == "succeeded"
            url = path + "/visualizations"
            kind = "probability" if binary else "prediction"
            curve = CURVE | {"kind": kind}
            assert c.post(url, json=curve | {"fixed": {}}).status_code == 422
            assert c.post(url, json=curve | {"version": 2}).status_code == 404
            response = c.post(url, json=curve).raise_for_status().json()
            assert response["columns"][0]["unit"] == "m"
            line = response["plot"]["series"]
            assert line[0]["shape"] == [5] and line[0]["x"] == [0, 0.25, 0.5, 0.75, 1]
            points = [[x, 0.5] for x in line[0]["x"]]
            predicted = (
                c.post(path + "/predict", json={"version": 1, "points": points})
                .raise_for_status()
                .json()
            )
            field = SURFACE | {"kind": kind}
            if binary:
                field["class_index"] = 1
            surface = c.post(url, json=field).raise_for_status().json()["plot"]
            assert surface["shape"] == [3, 3]
            expected = (
                c.post(
                    path + "/predict",
                    json={
                        "version": 1,
                        "points": [[x, s] for x in surface["y"] for s in surface["x"]],
                    },
                )
                .raise_for_status()
                .json()
            )
            flat = [v for row in surface["z"] for v in row]
            if binary:
                assert c.post(url, json={"kind": "parity", "version": 1}).status_code == 422
                for i in (0, 1):
                    assert line[i]["y"] == pytest.approx([v[i] for v in predicted["probabilities"]])
                assert flat == pytest.approx([v[1] for v in expected["probabilities"]])
                continue
            assert flat == pytest.approx([v[0] for v in expected["mean"]])
            compare_native(line[0])
            for statistic in ("variance", "std"):
                values = (
                    c.post(url, json=field | {"statistic": statistic})
                    .raise_for_status()
                    .json()["plot"]["z"]
                )
                assert [v for row in values for v in row] == pytest.approx(
                    [v[0] if statistic == "variance" else v[0] ** 0.5 for v in expected["variance"]]
                )
            assert line[0]["y"] == pytest.approx([v[0] for v in predicted["mean"]])
            noisy = c.post(url, json=curve | {"observation_noise": True}).raise_for_status().json()
            assert noisy["plot"]["series"][0]["upper"][2] > line[0]["upper"][2]
            parity = c.post(url, json={"kind": "parity", "version": 1}).raise_for_status().json()
            assert parity["plot"]["series"][1]["x"] == [1, 2, 4, 3]
            training = (
                c.post(
                    path + "/predict",
                    json={"version": 1, "points": [[0, 0], [0.25, 1], [0.6, 0], [1, 1]]},
                )
                .raise_for_status()
                .json()
            )
            assert parity["plot"]["series"][1]["y"] == pytest.approx(
                [p[0] for p in training["mean"]]
            )
            for acq in (
                {"type": "PosteriorStandardDeviation"},
                {"type": "qLogExpectedImprovement", "direction": "minimize", "best_f": 1},
            ):
                args = {"kind": "acquisition", "acquisition": acq}
                series = (
                    c.post(url, json=CURVE | args).raise_for_status().json()["plot"]["series"][0]
                )
                z = c.post(url, json=SURFACE | args).raise_for_status().json()["plot"]["z"]
                score = (
                    c.post(
                        path + "/acquisitions/evaluate",
                        json={"version": 1, "acquisition": acq, "points": [[0.5, 0.5]]},
                    )
                    .raise_for_status()
                    .json()
                )
                assert series["y"][2] == pytest.approx(score["value"])
                assert z[1][1] == pytest.approx(score["value"])
        assert len(c.get(base + "experiments").json()) == 2


def compare_native(line: dict) -> None:
    """Check both interval bounds against a separately fitted native GP."""
    import torch
    from robotorchan.models import get_model_constructor
    from robotorchan.visualization import prepare_posterior_data

    torch.set_num_threads(1)
    torch.manual_seed(17)
    model = get_model_constructor("SingleTaskGP")(
        train_X=torch.tensor([[0, 0], [0.25, 1], [0.6, 0], [1, 1]], dtype=torch.float64),
        train_Y=torch.tensor([[1], [2], [4], [3]], dtype=torch.float64),
    )
    model.fit(optimizer_kwargs={"options": {"maxiter": 100}})
    model.eval()
    grid = torch.tensor([[i / 4, 0.5] for i in range(5)], dtype=torch.float64)
    direct = prepare_posterior_data(model, grid, show_observations=False).series[0]
    for field in ("lower", "upper", "y"):
        assert line[field] == pytest.approx(getattr(direct, field), rel=1e-5, abs=1e-7)
