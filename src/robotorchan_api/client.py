"""Synchronous HTTP client for local workflow sessions."""

import math
import re
from time import monotonic, sleep
from typing import Any, Self

import httpx
from pydantic import TypeAdapter

from .datasets import Dataset, Project, ProjectInput, Upload
from .model_contracts import Job, Model, ModelInput
from .operation_contracts import Run
from .workflow_contracts import Definition, Graph, Start, WorkflowRun


class APIError(Exception):
    """Safe server error with the request identifier for diagnostics."""

    def __init__(self, response: httpx.Response) -> None:
        error = response.json()
        self.status = response.status_code
        self.code = error["code"]
        self.request_id = error["request_id"]
        self.path = error["path"]
        super().__init__(f"{self.status} {self.code} ({self.request_id})")


def identifier(value: str) -> str:
    if not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("Expected a resource ID")
    return value


def duration(value: float) -> float:
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Expected a positive finite duration")
    return value


class Client:
    """Use as a context manager. Never use environment proxies or follow redirects."""

    def __init__(self, token: str, *, port: int = 8000, timeout: float = 30) -> None:
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid port")
        self.timeout = duration(timeout)
        self.http = httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1/",
            headers={"Authorization": f"Bearer {token.strip()}"},
            trust_env=False,
            timeout=self.timeout,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        self.http.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> bytes:
        response = self.http.request(method, path, **kwargs)
        if response.is_error:
            raise APIError(response)
        return response.raise_for_status().content

    def project(self, body: ProjectInput) -> Project:
        return Project.model_validate_json(
            self._request("POST", "projects", json=body.model_dump())
        )

    def upload(self, project_id: str, metadata: Upload, csv: bytes) -> Dataset:
        return Dataset.model_validate_json(
            self._request(
                "POST",
                f"projects/{identifier(project_id)}/datasets",
                files={"file": ("data.csv", csv)},
                data={"metadata": metadata.model_dump_json()},
            )
        )

    def model(self, project_id: str, body: ModelInput) -> Model:
        return Model.model_validate_json(
            self._request(
                "POST", f"projects/{identifier(project_id)}/models", json=body.model_dump()
            )
        )

    def register(self, project_id: str, graph: Graph) -> Definition:
        return Definition.model_validate_json(
            self._request(
                "POST", f"projects/{identifier(project_id)}/workflows", json=graph.model_dump()
            )
        )

    def definition(self, key: str) -> Definition:
        return Definition.model_validate_json(self._request("GET", f"workflows/{identifier(key)}"))

    def start(self, key: str, version: int, *, request_key: str | None = None) -> WorkflowRun:
        headers = {"Idempotency-Key": request_key} if request_key is not None else {}
        return WorkflowRun.model_validate_json(
            self._request(
                "POST",
                f"workflows/{identifier(key)}/runs",
                json=Start(version=version).model_dump(),
                headers=headers,
            )
        )

    def run(self, key: str) -> WorkflowRun:
        return WorkflowRun.model_validate_json(
            self._request("GET", f"workflow-runs/{identifier(key)}")
        )

    def cancel(self, key: str) -> WorkflowRun:
        return WorkflowRun.model_validate_json(
            self._request("POST", f"workflow-runs/{identifier(key)}/cancel")
        )

    def job(self, key: str) -> Job | Run:
        """Read a model or operation node job."""
        return TypeAdapter(Job | Run).validate_json(self._request("GET", f"jobs/{identifier(key)}"))

    def artifact(self, key: str) -> bytes:
        return self._request("GET", f"artifacts/{identifier(key)}/content")

    def wait(self, key: str, *, timeout: float = 300, interval: float = 0.5) -> WorkflowRun:
        """Return terminal states including failure. Timeout leaves the run active."""
        deadline = monotonic() + duration(timeout)
        duration(interval)
        while (remaining := deadline - monotonic()) > 0:
            try:
                run = WorkflowRun.model_validate_json(
                    self._request(
                        "GET",
                        f"workflow-runs/{identifier(key)}",
                        timeout=min(self.timeout, remaining),
                    )
                )
            except httpx.TimeoutException as exc:
                raise TimeoutError(key) from exc
            if run.status not in ("running", "queued", "cancel_requested"):
                return run
            sleep(max(0, min(interval, deadline - monotonic())))
        raise TimeoutError(key)
