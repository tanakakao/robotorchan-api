"""Versioned model and worker HTTP contracts."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, FiniteFloat

from .datasets import Column, Name, Strict, Version
from .optimization_contracts import Candidates, Optimization

REGRESSION = "SingleTaskGP"
BINARY = "BinarySingleTaskGPClassifier"
MULTI_FIDELITY = "SingleTaskMultiFidelityGP"
SUPPORTED = (REGRESSION, BINARY, MULTI_FIDELITY)


class ModelInput(Strict):
    """Select ordered input columns and one target in an immutable dataset."""

    type: Literal["SingleTaskGP", "BinarySingleTaskGPClassifier", "SingleTaskMultiFidelityGP"]
    dataset_id: Name
    dataset_version: Version
    inputs: list[Name] = Field(min_length=1, max_length=16)
    target: Name


class Spec(ModelInput):
    id: str
    project_id: str
    descriptor: dict
    digest: str
    dataset_checksum: str
    columns: list[Column]
    created_at: str
    adapter_id: Literal["robotorchan"] = "robotorchan"
    dtype: Literal["float64"] = "float64"
    device: Literal["cpu"] = "cpu"


class Fit(Strict):
    seed: int = Field(default=0, ge=0, le=2**31 - 1)


class Predict(Strict):
    version: Version
    points: list[Annotated[list[FiniteFloat], Field(min_length=1, max_length=16)]] = Field(
        min_length=1, max_length=256
    )
    observation_noise: bool = False


class Regression(BaseModel):
    kind: Literal["marginal"] = "marginal"
    version: int
    mean: list[list[FiniteFloat]]
    variance: list[list[FiniteFloat]]
    observation_noise: bool
    warnings: list[str]


class Classification(BaseModel):
    kind: Literal["binary"] = "binary"
    version: int
    classes: tuple[Literal[0], Literal[1]] = (0, 1)
    probabilities: list[list[FiniteFloat]]
    warnings: list[str]


class Trained(BaseModel):
    dataset_id: str
    dataset_version: int
    dataset_checksum: str
    descriptor_digest: str
    method: Literal["variational_elbo_adam", "exact_mll"]
    iteration_budget: int
    id: str
    model_id: str
    project_id: str
    version: int
    job_id: str
    seed: int
    checksum: str
    size: int
    created_at: str
    environment: dict[str, str]
    warnings: list[str]
    kind: Literal["model_state"] = "model_state"
    media_type: Literal["application/octet-stream"] = "application/octet-stream"
    schema_version: Literal[1] = 1


class Model(Spec):
    versions: list[Trained]
    capabilities: list[str]


class Job(BaseModel):
    id: str
    model_id: str
    project_id: str
    status: Literal["queued", "running", "succeeded", "failed", "cancelled", "interrupted"]
    seed: int
    created_at: str
    error: str | None
    version: int | None
    artifact_id: str | None
    operation: Literal["fit", "optimize"] = "fit"
    optimization: Optimization | None = None
    result: Candidates | None = None
    progress: None = None
