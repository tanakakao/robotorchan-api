"""Notebook helpers for an already running local API. No numerical imports."""

import json
import os
from pathlib import Path
from time import monotonic, sleep

import httpx


def objective(x: float, z: float) -> float:
    """Synthetic loss with its optimum at (0.3, 0.7)."""
    return (x - 0.3) ** 2 + (z - 0.7) ** 2


class Session:
    """Send only to loopback. Keep credentials out of notebook cells."""

    def __init__(self, chapter: str):
        file = (
            os.getenv("ROBOTORCHAN_TOKEN_FILE")
            or input("CLI が表示したトークンファイルのパスを入力してください ").strip()
        )
        port = int(os.getenv("ROBOTORCHAN_PORT", "8000"))
        self.client = httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1/",
            headers={"Authorization": "Bearer " + Path(file).read_text().strip()},
            trust_env=False,
            timeout=120,
        )
        project = self.post("projects", {"name": chapter})
        self.base = f"projects/{project['id']}/"

    def get(self, path: str) -> dict:
        return self.client.get(path).raise_for_status().json()

    def post(self, path: str, body: dict) -> dict:
        return self.client.post(path, json=body).raise_for_status().json()

    def wait(self, job: dict, collection: str = "jobs") -> dict:
        end = monotonic() + 300
        while monotonic() < end:
            current = self.get(f"{collection}/{job['id']}")
            if current["status"] == "succeeded":
                return current
            if current["status"] not in ("queued", "running", "cancel_requested"):
                raise RuntimeError(current.get("error") or current["status"])
            sleep(0.25)
        raise TimeoutError(job["id"])

    def curve(self) -> dict:
        """Register six feasible observations in the declared input order."""
        points = [(0, 1), (1, 0), (0.2, 0.4), (0.4, 0.8), (0.8, 0.3), (0.7, 0.9)]
        csv = "x,z,y\n" + "".join(f"{x},{z},{objective(x, z)}\n" for x, z in points)
        metadata = {
            "name": "loss",
            "columns": [{"name": "x"}, {"name": "z"}, {"name": "y", "role": "target"}],
        }
        dataset = (
            self.client.post(
                self.base + "datasets",
                files={"file": ("loss.csv", csv)},
                data={"metadata": json.dumps(metadata)},
            )
            .raise_for_status()
            .json()
        )
        return self.post(
            self.base + "models",
            {
                "type": "SingleTaskGP",
                "dataset_id": dataset["id"],
                "dataset_version": dataset["version"],
                "inputs": ["x", "z"],
                "target": "y",
            },
        )

    def fit(self, model: dict, seed: int) -> dict:
        return self.wait(self.post(f"models/{model['id']}/fit", {"seed": seed}))
