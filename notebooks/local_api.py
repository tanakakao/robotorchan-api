"""Notebook helpers for an already running local API. No numerical imports."""

import json
import os
from pathlib import Path
from time import monotonic, sleep

import httpx


FORMULATION_COLUMNS = [
    {"name": "sample", "role": "metadata", "dtype": "string"},
    {"name": "x", "role": "input"},
    {"name": "z", "role": "input"},
    {"name": "y", "role": "target"},
    {"name": "passed", "role": "target", "dtype": "int64"},
]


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

    def upload_csv(self, path: Path, columns: list[dict[str, str]]) -> dict:
        """Upload an immutable CSV with its complete, ordered column description."""
        return (
            self.client.post(
                self.base + "datasets",
                files={"file": (path.name, path.read_bytes(), "text/csv")},
                data={"metadata": json.dumps({"name": path.stem, "columns": columns})},
            )
            .raise_for_status()
            .json()
        )

    def fit(self, model: dict, seed: int) -> dict:
        return self.wait(self.post(f"models/{model['id']}/fit", {"seed": seed}))
