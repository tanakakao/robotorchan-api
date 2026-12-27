"""Independent CLI and spawn worker compared with the public native model classes."""

import json
import socket
import sqlite3
import subprocess
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import httpx


@contextmanager
def server(root: Path) -> Iterator[httpx.Client]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        ["robotorchan-api", "serve", "--data-dir", str(root), "--port", str(port)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        token = Path(process.stdout.readline().strip().split(": ", 1)[1]).read_text()
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1/", trust_env=False, timeout=90
        ) as client:
            for _ in range(150):
                assert process.poll() is None
                try:
                    client.get("info")
                    break
                except httpx.ConnectError:
                    time.sleep(0.1)
            assert client.get("jobs/unknown").status_code == 401
            client.headers["Authorization"] = "Bearer " + token
            yield client
    finally:
        process.terminate()
        process.wait(timeout=45)


def wait(client: httpx.Client, key: str) -> dict:
    for _ in range(600):
        job = client.get("jobs/" + key).raise_for_status().json()
        if job["status"] not in ("queued", "running", "cancel_requested"):
            return job
        time.sleep(0.2)
    raise AssertionError("fit timed out")


POINTS = [[0.15], [0.65]]
ROWS = [(i / 7, (i / 7) ** 2, int(i >= 4)) for i in range(8)]


def compare(binary: bool, result: dict) -> None:
    import numpy as np
    import torch
    from robotorchan.models import get_model_constructor

    torch.set_num_threads(1)
    torch.manual_seed(17)
    x = torch.tensor([[row[0]] for row in ROWS], dtype=torch.float64)
    y = torch.tensor(
        [[row[2 if binary else 1]] for row in ROWS], dtype=torch.int64 if binary else torch.float64
    )
    points = torch.tensor(POINTS, dtype=torch.float64)
    model = get_model_constructor("BinarySingleTaskGPClassifier" if binary else "SingleTaskGP")(
        train_X=x, train_Y=y
    )
    if binary:
        model.fit(epochs=60)
    else:
        model.fit(optimizer_kwargs={"options": {"maxiter": 100}})
    model.eval()
    with torch.no_grad():
        if binary:
            assert result["classes"] == [0, 1] and "mean" not in result
            expected = {"probabilities": model.predict_proba(points)}
        else:
            posterior = model.posterior(points, observation_noise=result["observation_noise"])
            expected = {"mean": posterior.mean, "variance": posterior.variance}
        for name, value in expected.items():
            np.testing.assert_allclose(result[name], value.numpy(), rtol=1e-6, atol=1e-8)


def test_model_lifecycle(tmp_path: Path) -> None:
    predictions = {}
    bundles = {}
    with server(tmp_path) as client:
        project = client.post("projects", json={"name": "demo"}).raise_for_status().json()["id"]
        url = f"projects/{project}/models"
        csv = "x,y,label\n" + "".join(f"{x},{y},{label}\n" for x, y, label in ROWS)
        metadata = {
            "name": "curve",
            "columns": [
                {"name": "x"},
                {"name": "y", "role": "target"},
                {"name": "label", "role": "target", "dtype": "int64"},
            ],
        }
        dataset = (
            client.post(
                f"projects/{project}/datasets",
                files={"file": ("sample.csv", csv)},
                data={"metadata": json.dumps(metadata)},
            )
            .raise_for_status()
            .json()["id"]
        )
        spec = {
            "type": "SingleTaskGP",
            "inputs": ["x"],
            "target": "y",
            "dataset_id": dataset,
            "dataset_version": 1,
        }
        assert client.post(url, json={**spec, "type": "invalid"}).status_code == 422
        if find_spec("robotorchan") is None:
            assert client.post(url, json=spec).status_code == 503
            return
        assert (
            client.post(url, json={**spec, "type": "BinarySingleTaskGPClassifier"}).status_code
            == 422
        )
        assert client.post(url, json={**spec, "inputs": ["y"]}).status_code == 422
        unused = client.post(url, json=spec).raise_for_status().json()["id"]
        assert client.delete("models/" + unused).status_code == 204
        assert client.get(url).json() == []
        for binary in (False, True):
            if binary:
                spec.update(type="BinarySingleTaskGPClassifier", target="label")
            model = client.post(url, json=spec).raise_for_status().json()
            path = "models/" + model["id"]
            assert not model["versions"]
            payload = {"version": 1, "points": POINTS}
            assert client.post(path + "/predict", json=payload).status_code == 404
            headers = {"Idempotency-Key": model["id"]}
            job = client.post(path + "/fit", json={"seed": 17}, headers=headers)
            assert job.status_code == 202
            key = job.json()["id"]
            assert job.headers["location"] == "/api/v1/jobs/" + key
            assert (
                client.post(path + "/fit", json={"seed": 17}, headers=headers).json()["id"] == key
            )
            assert client.post(path + "/fit", json={"seed": 1}, headers=headers).status_code == 409
            done = wait(client, key)
            assert done["status"] == "succeeded", done
            artifact = "artifacts/" + done["artifact_id"]
            meta = client.get(artifact).raise_for_status().json()
            state = client.get(artifact + "/content").raise_for_status().content
            assert sha256(state).hexdigest() == meta["checksum"]
            assert meta["seed"] == 17 and meta["version"] == 1
            assert client.delete(path).status_code == 409
            assert client.get(path + "/export").status_code == 422
            assert client.get(path + "/export?version=2").status_code == 404
            bundles[path] = client.get(path + "/export?version=1").raise_for_status().content
            record = client.get(f"experiments/{key}/export").raise_for_status()
            assert record.json()["runtime"]["revision"] == meta["environment"]["revision"]
            assert record.json()["output"] == meta
            assert record.json()["inputs"]["model"]["id"] == model["id"]
            with ZipFile(BytesIO(bundles[path])) as archive:
                assert archive.read("state.npz") == state
                assert archive.read("training.csv") == csv.encode()
                assert json.loads(archive.read("dataset.json"))["version"] == 1
                assert archive.read("experiment.json") == record.content
            history = client.get(f"projects/{project}/experiments?limit=1").json()
            assert (
                history[0]["id"] == key
                and history[0]["checksum"] == sha256(record.content).hexdigest()
            )
            result = client.post(path + "/predict", json=payload).raise_for_status().json()
            compare(binary, result)
            predictions[path] = result
            noisy = client.post(path + "/predict", json={**payload, "observation_noise": True})
            if binary:
                assert noisy.status_code == 422
            else:
                compare(False, noisy.raise_for_status().json())
                study = (
                    client.post(
                        f"projects/{project}/studies",
                        json={"history_model_id": model["id"], "bounds": {"x": [0, 1]}},
                    )
                    .raise_for_status()
                    .json()
                )
                route = "studies/" + study["id"]
                assert study["dataset_checksum"] == model["dataset_checksum"]
                assert len(client.get(route + "/trials").json()) == len(ROWS)
                proposal = (
                    client.post(route + "/ask", json={"revision": 0}).raise_for_status().json()
                )
                trial = wait(client, proposal["id"])["result"]["trial"]
                point = trial["record"]["params"]["x"]
                change = (
                    client.post(
                        route + "/tell",
                        json={"revision": 1, "trial_id": trial["id"], "value": point**2},
                    )
                    .raise_for_status()
                    .json()
                )
                assert change["trial"]["record"]["value"] == point**2
            assert (
                client.post(path + "/predict", json={**payload, "points": [[1.0, 2.0]]}).status_code
                == 422
            )
        assert client.delete(f"datasets/{dataset}?version=1").status_code == 409
        revised = (
            client.post(
                f"projects/{project}/datasets/{dataset}/versions?version=1",
                files={"file": ("new.csv", csv + "0.9,0.81,1\n")},
                data={"metadata": json.dumps(metadata)},
            )
            .raise_for_status()
            .json()
        )
        assert revised["version"] == 2
        assert client.delete(f"datasets/{dataset}?version=2").status_code == 409
        with closing(sqlite3.connect(tmp_path / "metadata.sqlite3")) as db, db:
            for name in ("cancel", "restart"):
                db.execute(
                    "INSERT INTO jobs VALUES (?,?,?,?,?,?,?,NULL)",
                    (
                        name,
                        model["id"],
                        name,
                        name,
                        "running" if name == "restart" else "queued",
                        0,
                        "test",
                    ),
                )
        assert client.post("jobs/cancel/cancel").raise_for_status().json()["status"] == "cancelled"
    with server(tmp_path) as client:
        assert client.get("jobs/restart").json()["status"] == "interrupted"
        for path, result in predictions.items():
            assert client.get(path + "/export?version=1").content == bundles[path]
            again = client.post(path + "/predict", json=payload).raise_for_status().json()
            assert again == result
        file = next(p for p in (tmp_path / "artifacts").iterdir() if p.read_bytes() == csv.encode())
        original = file.read_bytes()
        file.write_bytes(b"broken")
        assert client.get(path + "/export?version=1").status_code == 503
        retry = client.post(path + "/fit", json={}).raise_for_status().json()
        assert wait(client, retry["id"])["status"] == "failed"
        file.write_bytes(original)
        assert client.post(path + "/predict", json=payload).raise_for_status().json() == result
        assert len(client.get(path).json()["versions"]) == 1
        refit = client.post(path + "/fit", json={"seed": 18}).raise_for_status().json()
        completed = wait(client, refit["id"])
        assert completed["status"] == "succeeded" and completed["version"] == 2
        assert client.post(path + "/predict", json=payload).raise_for_status().json() == result
        with closing(sqlite3.connect(tmp_path / "metadata.sqlite3")) as db, db:
            db.execute(
                "UPDATE trained SET metadata=json_set(metadata,'$.dataset_version',2) WHERE model_id=? AND version=2",
                (model["id"],),
            )
        assert client.get(path + "/export?version=2").status_code == 503
        assert client.get(path + "/export?version=1").content == bundles[path]
        with closing(sqlite3.connect(tmp_path / "metadata.sqlite3")) as db, db:
            db.execute("UPDATE outputs SET payload=? WHERE id=?", (b"bad", completed["id"]))
            db.execute("UPDATE trained SET state=? WHERE model_id=?", (b"bad", model["id"]))
        assert client.get(f"experiments/{completed['id']}/export").status_code == 503
        assert client.get(artifact + "/content").status_code == 503
        assert client.post(path + "/predict", json=payload).status_code == 503
