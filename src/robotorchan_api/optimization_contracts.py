"""Bounded, typed inputs for native acquisition functions and optimizers."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, FiniteFloat, model_validator

from .datasets import Name, Strict, Version

Point = Annotated[list[FiniteFloat], Field(min_length=1, max_length=16)]
Points = Annotated[list[Point], Field(min_length=1, max_length=128)]
Seed = Annotated[int, Field(ge=0, le=2**31 - 1)]


class ModelRef(Strict):
    model_id: Name
    version: Version


class OutcomeLimit(ModelRef):
    """An independent second regression representing an upper outcome limit."""

    upper: FiniteFloat


class Improvement(Strict):
    type: Literal["qLogExpectedImprovement"]
    direction: Literal["maximize", "minimize"]
    best_f: FiniteFloat
    outcome: OutcomeLimit | None = None


class Hypervolume(Strict):
    """Two objectives, both maximized in the given order."""

    type: Literal["qLogExpectedHypervolumeImprovement"]
    second: ModelRef
    ref_point: list[FiniteFloat] = Field(min_length=2, max_length=2)


class Exploration(Strict):
    type: Literal["PosteriorStandardDeviation"]


class Design(Strict):
    type: Literal["qNegIntegratedPosteriorVariance"]
    mc_points: Points


class Fidelity(Strict):
    """Last input dimension is normalized data fidelity, with target 1."""

    type: Literal["qMultiFidelityLowerBoundMaxValueEntropy"]
    candidate_set: Points
    fixed_cost: FiniteFloat = Field(gt=0)
    fidelity_weight: FiniteFloat = Field(gt=0)
    direction: Literal["maximize", "minimize"]


Acquisition = Annotated[
    Improvement | Hypervolume | Exploration | Design | Fidelity, Field(discriminator="type")
]


VERIFIED_ACQUISITIONS = frozenset(
    {
        "qLogExpectedImprovement",
        "qLogExpectedHypervolumeImprovement",
        "PosteriorStandardDeviation",
        "qNegIntegratedPosteriorVariance",
        "qMultiFidelityLowerBoundMaxValueEntropy",
    }
)


class Query(Strict):
    version: Version
    acquisition: Acquisition
    seed: Seed = 0

    def secondary(self) -> ModelRef | None:
        if isinstance(self.acquisition, Hypervolume):
            return self.acquisition.second
        if isinstance(self.acquisition, Improvement):
            return self.acquisition.outcome
        return None


class Evaluation(Query):
    """A single joint batch, not a list of independent evaluations."""

    points: list[Point] = Field(min_length=1, max_length=4)


class Inequality(Strict):
    """Per-point input inequality dot(coefficients, x) >= rhs."""

    coefficients: Point
    rhs: FiniteFloat


class Optimization(Query):
    model_id: Name
    bounds: list[Point] = Field(min_length=2, max_length=2)
    q: int = Field(default=1, ge=1, le=4)
    integer_dim: int | None = Field(default=None, ge=0, le=15)
    inequality: Inequality | None = None
    num_restarts: int = Field(default=3, ge=1, le=8)
    raw_samples: int = Field(default=64, ge=8, le=256)

    @model_validator(mode="after")
    def validate_domain(self) -> Self:
        lo, hi = self.bounds
        if len(lo) != len(hi) or any(lower >= upper for lower, upper in zip(lo, hi)):
            raise ValueError("Bounds must be strictly ordered")
        i = self.integer_dim
        if i is not None:
            if (
                i >= len(lo)
                or len(lo) < 2
                or self.q != 1
                or self.inequality
                or isinstance(self.acquisition, Fidelity)
                or not lo[i].is_integer()
                or not hi[i].is_integer()
                or hi[i] - lo[i] > 15
                or max(abs(lo[i]), abs(hi[i])) > 2**53
            ):
                raise ValueError("Unsupported mixed domain")
        if self.inequality:
            a = self.inequality.coefficients
            if (
                len(a) != len(lo)
                or not any(a)
                or sum(max(c * lower, c * upper) for c, lower, upper in zip(a, lo, hi))
                <= self.inequality.rhs
            ):
                raise ValueError("No strictly feasible interior")
        if isinstance(self.acquisition, Fidelity) and (lo[-1] < 0 or hi[-1] != 1):
            raise ValueError("Fidelity bounds must end at 1")
        return self


class Score(BaseModel):
    value: FiniteFloat
    warnings: list[str]


class Candidates(Score):
    candidates: list[Point]
    optimizer: Literal["botorch"] = "botorch"
