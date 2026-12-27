"""Exercise native Study persistence through independent CLI lifetimes."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path

import httpx
from test_models import server, wait

SPEC = {
    "bounds": {"z": [0, 1], "x": [0, 1]},
    "direction": "minimize",
    "seed": 7,
    "n_initial_trials": 2,
    "inequalities": [{"coefficients": {"x": 1, "z": 1}, "rhs": 0.5}],
}


def race(c: httpx.Client, path: str, body: dict, status: int) -> httpx.Response:
    with ThreadPoolExecutor(2) as pool:
        responses = list(
            pool.map(
                lambda i: c.post(path, json=body, headers={"Idempotency-Key": f"{path}-{i}"}),
                range(2),
            )
        )
    assert sorted(r.status_code for r in responses) == [status, 409]
    return next(r for r in responses if r.status_code == status)


def test_studies(tmp_path: Path) -> None:
    with server(tmp_path) as c:
        project = c.post("projects", json={"name": "BO"}).raise_for_status().json()["id"]
        path = f"projects/{project}/studies"
        assert c.get(path, headers={"Authorization": "Bearer invalid"}).status_code == 401
        assert c.post(path, json=SPEC | {"bounds": {"z": [1, 0]}}).status_code == 422
        assert c.post(path, json=SPEC | {"bounds": {"z": [0, 1]}}).status_code == 422
        assert c.post("studies/unknown/ask", json={"revision": 0}).status_code == 404
        response = c.post(path, json=SPEC)
        if find_spec("robotorchan") is None:
            assert response.status_code == 503
            return
        study = response.raise_for_status().json()
        assert c.get(path).json() == [study]
        route = "studies/" + study["id"]
        ask = route + "/ask"
        tell = route + "/tell"
        first = race(c, ask, {"revision": 0}, 202)
        job_id = first.json()["id"]
        assert first.headers["Location"] == "/api/v1/jobs/" + job_id
        job = wait(c, job_id)
        assert job["status"] == "succeeded"
        trial = job["result"]["trial"]
        assert trial["record"]["state"] == "RUNNING"
        assert c.get(route + "/history?revision=1").status_code == 409
        assert c.post(ask, json={"revision": 1}).status_code == 409
        headers = {"Idempotency-Key": first.request.headers["Idempotency-Key"]}
    with server(tmp_path) as c:
        assert c.get(route).json()["pending_trial_id"] == trial["id"]
        assert c.post(ask, json={"revision": 0}, headers=headers).json() == job
        body = {"revision": 1, "trial_id": trial["id"], "value": 2.0}
        assert c.post(tell, json=body, headers=headers).status_code == 409
        assert c.post(tell, json=body | {"trial_id": "0" * 32}).status_code == 409
        assert c.post(tell, json=body | {"state": "FAIL"}).status_code == 422
        told = race(c, tell, body, 200)
        headers = {"Idempotency-Key": told.request.headers["Idempotency-Key"]}
        assert c.post(tell, json=body | {"value": 3}, headers=headers).status_code == 409
        assert c.post(tell, json=body | {"revision": 2}).status_code == 409
        second = wait(c, c.post(ask, json={"revision": 2}).raise_for_status().json()["id"])
        assert (
            c.post(
                tell, json={"revision": 3, "trial_id": second["result"]["trial"]["id"], "value": 1}
            ).json()["revision"]
            == 4
        )
        with closing(sqlite3.connect(tmp_path / "metadata.sqlite3")) as db, db:
            db.execute(
                "INSERT INTO study_requests VALUES ('restart',?,NULL,'digest','ask','running',4,'stamp',NULL,NULL)",
                (study["id"],),
            )
    with server(tmp_path) as c:
        assert c.get("jobs/restart").json()["status"] == "interrupted"
        with closing(sqlite3.connect(tmp_path / "metadata.sqlite3")) as db, db:
            db.execute(
                "INSERT INTO study_requests VALUES ('cancel',?,NULL,'digest','ask','queued',4,'stamp',NULL,NULL)",
                (study["id"],),
            )
        assert c.post("jobs/cancel/cancel").json()["status"] == "cancelled"
        assert c.post(tell, json=body, headers=headers).json() == told.json()
        third = wait(c, c.post(ask, json={"revision": 4}).raise_for_status().json()["id"])
        assert third["status"] == "succeeded"
        assert (
            c.post(
                tell,
                json={"revision": 5, "trial_id": third["result"]["trial"]["id"], "state": "FAIL"},
            ).json()["revision"]
            == 6
        )
        events = c.get(f"projects/{project}/experiments").raise_for_status().json()
        completed = [e for e in events if e["status"] == "succeeded"]
        assert len(completed) == 6
        assert c.get(f"experiments/{job_id}/export").json()["output"] == job["result"]
        assert c.get("experiments/cancel/export").status_code == 404
        last = next(e for e in completed if e["operation"] == "tell")
        assert (
            c.get(f"experiments/{last['id']}/export").json()["output"]["trial"]["record"]["state"]
            == "FAIL"
        )
        history = c.get(route + "/trials").json()
        assert [t["record"]["state"] for t in history] == ["COMPLETE", "COMPLETE", "FAIL"]
        assert [t["record"]["value"] for t in history] == [2, 1, None]
        assert [t["seed"] for t in history] == [7, 8, 9]
        assert history[0]["record"]["params"] != history[1]["record"]["params"]
        for t in history:
            params = t["record"]["params"]
            assert list(params) == ["z", "x"]
            assert all(0 <= v <= 1 for v in params.values()) and sum(params.values()) >= 0.5
        assert c.get(route).json()["pending_trial_id"] is None
        assert c.get(route + "/history?revision=5").status_code == 409
        plot = c.get(route + "/history?revision=6").raise_for_status().json()
        assert plot["direction"] == "minimize"
        assert plot["plot"]["series"][1]["y"] == [2, 1]
        assert plot["plot"]["series"][0]["x"] == [0, 1]
