"""Fixed, typed dataflow contracts for the local worker."""

from graphlib import TopologicalSorter
from typing import Annotated, Literal, Self

from pydantic import Field, FiniteFloat, model_validator

from .datasets import Strict, Version
from .model_contracts import Fit
from .operation_contracts import Rotor
from .optimization_contracts import Points
from .queue import Status

NodeId = Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,47}$")]


class Train(Fit):
    id: NodeId
    operation: Literal["fit"]
    model_id: str = Field(pattern="^[0-9a-f]{32}$")


class UQ(Strict):
    id: NodeId
    operation: Literal["uq.propagate"]
    points: Points


class Sensor(Rotor):
    id: NodeId
    operation: Literal["twin.rotor"]


class Detect(Strict):
    id: NodeId
    operation: Literal["anomaly.mad"]
    alpha: FiniteFloat = Field(gt=0, lt=1)
    scale_floor: FiniteFloat | None = Field(default=None, gt=0)


Node = Annotated[Train | UQ | Sensor | Detect, Field(discriminator="operation")]


class Edge(Strict):
    source: NodeId
    output: Literal["trained", "acceleration"]
    target: NodeId
    input: Literal["model", "training", "calibration", "evaluation"]


INPUTS = {
    "fit": set(),
    "uq.propagate": {"model"},
    "twin.rotor": set(),
    "anomaly.mad": {"training", "calibration", "evaluation"},
}
OUTPUTS = {"fit": "trained", "twin.rotor": "acceleration"}


class Graph(Strict):
    nodes: list[Node] = Field(min_length=1, max_length=16)
    edges: list[Edge] = Field(max_length=48)

    def bindings(self, key: str) -> dict[str, str]:
        return {e.input: e.source for e in self.edges if e.target == key}

    def order(self) -> list[str]:
        return list(
            TopologicalSorter(
                {n.id: set(self.bindings(n.id).values()) for n in self.nodes}
            ).static_order()
        )

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        nodes = {n.id: n for n in self.nodes}
        if len(nodes) != len(self.nodes):
            raise ValueError("Duplicate node")
        for edge in self.edges:
            if edge.source not in nodes or edge.target not in nodes:
                raise ValueError("Unknown endpoint")
        self.order()
        for e in self.edges:
            expected = "trained" if e.input == "model" else "acceleration"
            if OUTPUTS.get(nodes[e.source].operation) != e.output or e.output != expected:
                raise ValueError("Incompatible ports")
        for n in self.nodes:
            refs = self.bindings(n.id)
            if refs.keys() != INPUTS[n.operation] or len(refs) != sum(
                e.target == n.id for e in self.edges
            ):
                raise ValueError("Each required input must be connected once")
            if isinstance(n, Detect):
                sensors = [nodes[k] for k in refs.values()]
                if (
                    len({s.model_dump_json(exclude={"id"}) for s in sensors}) != 3
                    or len({s.sampling_rate_hz for s in sensors}) != 1
                ):
                    raise ValueError("Use distinct signals with matching sample rates")
        return self


class Definition(Graph):
    id: str
    project_id: str
    version: Version = 1
    created_at: str


class Start(Strict):
    version: Version


class NodeState(Strict):
    status: Status | Literal["waiting", "skipped"] = "waiting"
    job_id: str | None = None
    artifact_id: str | None = None
    error: str | None = None
    resource_id: str | None = None
    version: Version | None = None


class WorkflowRun(Strict):
    id: str
    project_id: str
    workflow_id: str
    version: Version
    created_at: str
    finished_at: str | None = None
    status: Status = "running"
    nodes: dict[str, NodeState]
