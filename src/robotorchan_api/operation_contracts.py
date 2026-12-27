"""Static operation contracts. Discovery never imports optional numerical packages."""

import json
from importlib.metadata import distribution, version
from typing import Literal, Self

from packaging.requirements import Requirement
from pydantic import Field, FiniteFloat, model_validator

from .datasets import Name, Strict, Version
from .optimization_contracts import ModelRef, Points, Seed
from .queue import JobState


class Scenarios(ModelRef):
    points: Points


class Moments(Strict):
    mean: FiniteFloat
    variance: FiniteFloat
    input_variance: FiniteFloat
    conditional_variance: FiniteFloat


class Gradients(Strict):
    inputs: list[str]
    gradients: list[list[FiniteFloat]]


class DatasetRef(Strict):
    dataset_id: Name
    version: Version


class Monitoring(Strict):
    training: DatasetRef
    calibration: DatasetRef
    evaluation: DatasetRef
    features: list[Name] = Field(min_length=1, max_length=16)
    alpha: FiniteFloat = Field(gt=0, lt=1)
    scale_floor: FiniteFloat | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def separate(self) -> Self:
        if len(
            {r.dataset_id for r in (self.training, self.calibration, self.evaluation)}
        ) != 3 or len(set(self.features)) != len(self.features):
            raise ValueError("Use distinct datasets and unique features")
        return self


class Decisions(Strict):
    score: list[FiniteFloat]
    p_value: list[FiniteFloat]
    decision: list[Literal["normal", "alert", "abstain"]]
    support: list[str]
    reason: list[str]


class Rotor(Strict):
    rpm: FiniteFloat = Field(ge=0, le=6000)
    sampling_rate_hz: int = Field(ge=100, le=20000)
    samples: int = Field(ge=16, le=2048)
    frequency_hz: FiniteFloat = Field(gt=0)
    amplitude_n: FiniteFloat = Field(default=1, gt=0, le=100)
    noise_std: FiniteFloat = Field(default=0, ge=0, le=100)
    seed: Seed = 0

    @model_validator(mode="after")
    def nyquist(self) -> Self:
        if self.frequency_hz >= self.sampling_rate_hz / 2:
            raise ValueError("Frequency must be below Nyquist")
        return self


class Measurement(DatasetRef):
    artifact_id: str
    sampling_rate_hz: FiniteFloat
    samples: int
    unit: str


class Simulation(Strict):
    plant: Literal["integrator"]
    initial: FiniteFloat = Field(ge=-10, le=10)
    horizon: int = Field(ge=1, le=32)
    steps: int = Field(ge=1, le=64)
    input_limit: FiniteFloat = Field(gt=0, le=10)


class Trajectory(Strict):
    time_s: list[FiniteFloat]
    states: list[FiniteFloat]
    actions: list[FiniteFloat]


Request = Scenarios | Monitoring | Rotor | Simulation
Result = Moments | Gradients | Decisions | Measurement | Trajectory
OperationId = Literal[
    "uq.propagate", "sensitivity.local", "anomaly.mad", "twin.rotor", "mpc.simulate"
]


class Operation(Strict):
    id: str
    adapter_id: str
    version: Literal[1] = 1
    package: str | None
    required_version: str | None
    revision: str | None
    dependencies: dict[str, str]
    status: Literal["available", "missing", "incompatible", "planned"]
    available: bool
    resource_types: list[str]
    input_schema: dict | None
    output_schema: dict | None


class Run(JobState):
    operation: OperationId
    result: Result | None
    artifact_id: str | None


class Report(Strict):
    schema_version: Literal[1] = 1
    id: str
    project_id: str
    operation: OperationId
    request: Request
    result: Result
    runtime: dict[str, str]
    warnings: list[str]


class RunArtifact(Strict):
    id: str
    project_id: str
    kind: Literal["operation_result"] = "operation_result"
    media_type: Literal["application/json"] = "application/json"
    schema_version: Literal[1] = 1
    size: int
    checksum: str


PINS = {
    "robotorchan": (
        "0.1.0",
        "10cd0a796b4585e8de81405e16e70f77b3d5be48",
        ("numpy", "scipy", "torch", "gpytorch", "botorch", "linear_operator"),
    ),
    "robotorchan-anomaly": ("0.2.0", "13f03cda14f3388636d4e3c33cc4991ff4855247", ("numpy",)),
    "robotorchan-twin": (
        "0.1.0",
        "76905011ec47fe708832f7bb887f8ed0674ca55d",
        ("numpy", "scipy", "ross-rotordynamics", "plotly"),
    ),
    "robotorchan-mpc": (
        "0.1.0",
        "2bb46fe989040e10a0751d3efb699cc5fbd53a1f",
        ("numpy", "scipy", "osqp"),
    ),
}
REGISTRY = {
    "uq.propagate": ("robotorchan", Scenarios, Moments, ["model_version"]),
    "sensitivity.local": ("robotorchan", Scenarios, Gradients, ["model_version"]),
    "anomaly.mad": ("robotorchan-anomaly", Monitoring, Decisions, ["dataset_version"]),
    "twin.rotor": ("robotorchan-twin", Rotor, Measurement, ["sensor_dataset"]),
    "mpc.simulate": ("robotorchan-mpc", Simulation, Trajectory, ["simulated_plant"]),
}


def describe(key: str) -> Operation:
    if key == "reliability":
        return Operation(
            id=key,
            adapter_id=key,
            package=None,
            required_version=None,
            revision=None,
            dependencies={},
            status="planned",
            available=False,
            resource_types=[],
            input_schema=None,
            output_schema=None,
        )
    package, request, result, resources = REGISTRY[key]
    required, revision, dependencies = PINS[package]
    versions = {}
    status = "missing"
    try:
        dist = distribution(package)
        versions[package] = dist.version
        source = json.loads(dist.read_text("direct_url.json") or "{}")
        status = (
            "available"
            if dist.version == required and source.get("vcs_info", {}).get("commit_id") == revision
            else "incompatible"
        )
        for dep in dependencies:
            versions[dep] = version(dep)
        for raw in dist.requires or ():
            req = Requirement(raw)
            extra = "qp" if package == "robotorchan-mpc" else ""
            if req.marker and not req.marker.evaluate({"extra": extra}):
                continue
            versions[req.name] = version(req.name)
            if versions[req.name] not in req.specifier:
                status = "incompatible"
    except ImportError:
        if status != "incompatible":
            status = "missing"
    except (OSError, ValueError, AttributeError):
        status = "incompatible"
    return Operation(
        id=key,
        adapter_id=package,
        package=package,
        required_version=required,
        revision=revision,
        dependencies=versions,
        status=status,
        available=status == "available",
        resource_types=resources,
        input_schema=request.model_json_schema(),
        output_schema=result.model_json_schema(),
    )


def adapters() -> list[str]:
    """List only adapters whose pinned operation dependencies are available."""
    return sorted({item.adapter_id for key in REGISTRY if (item := describe(key)).available})
