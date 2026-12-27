"""Bounded raw-coordinate visualization requests and renderer-independent data."""

import math
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, FiniteFloat, computed_field, model_validator

from .datasets import Column, Name, Strict, Version
from .optimization_contracts import Exploration, Improvement, Seed


class Axis(Strict):
    name: Name
    lower: FiniteFloat
    upper: FiniteFloat

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.upper <= self.lower or not math.isfinite(self.upper - self.lower):
            raise ValueError("Expected a finite increasing range")
        return self


class Grid(Strict):
    version: Version
    axes: list[Axis] = Field(min_length=1, max_length=2)
    fixed: dict[Name, FiniteFloat] = Field(default_factory=dict, max_length=15)
    resolution: int | None = Field(default=None, ge=2, le=256)
    step: FiniteFloat | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_grid(self) -> Self:
        names = {a.name for a in self.axes}
        if len(names) != len(self.axes) or names.intersection(self.fixed):
            raise ValueError("Each dimension must occur exactly once")
        if len(names) == 2 and (self.step is not None or (self.resolution or 0) > 32):
            raise ValueError("Surfaces require resolution up to 32")
        if self.step is not None:
            a = self.axes[0]
            if self.resolution is not None or not 1 <= (a.upper - a.lower) / self.step < 256 - 1e-9:
                raise ValueError("Use step alone for a slice of 2 to 256 points")
        return self


class Prediction(Grid):
    kind: Literal["prediction"]
    observation_noise: bool = False
    statistic: Literal["mean", "variance", "std"] = "mean"

    @model_validator(mode="after")
    def validate_statistic(self) -> Self:
        if len(self.axes) == 1 and self.statistic != "mean":
            raise ValueError("Curve reports mean and marginal interval")
        return self


class Probability(Grid):
    kind: Literal["probability"]
    class_index: int | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def select_class(self) -> Self:
        if (len(self.axes) == 2) != (self.class_index is not None):
            raise ValueError("Select one class for a surface only")
        return self


class AcquisitionPlot(Grid):
    kind: Literal["acquisition"]
    acquisition: Exploration | Improvement
    seed: Seed = 0

    @model_validator(mode="after")
    def single_model(self) -> Self:
        if isinstance(self.acquisition, Improvement) and self.acquisition.outcome is not None:
            raise ValueError("Only single-model slices are supported")
        return self


class Parity(Strict):
    kind: Literal["parity"]
    version: Version


ModelPlot = Annotated[
    Prediction | Probability | AcquisitionPlot | Parity, Field(discriminator="kind")
]


class Objective(Strict):
    name: Name
    direction: Literal["maximize", "minimize"]


class Limit(Strict):
    name: Name
    upper: FiniteFloat


class Pareto(Strict):
    version: Version
    objectives: list[Objective] = Field(min_length=2, max_length=2)
    constraint: Limit | None = None
    reference_point: list[FiniteFloat] | None = Field(default=None, min_length=2, max_length=2)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if self.objectives[0].name == self.objectives[1].name:
            raise ValueError("Two distinct objectives required")
        return self


class Series(BaseModel):
    name: str
    kind: Literal["line", "scatter"]
    x: list[FiniteFloat]
    y: list[FiniteFloat]
    lower: list[FiniteFloat] | None
    upper: list[FiniteFloat] | None
    interval_label: str | None

    @computed_field
    @property
    def shape(self) -> list[int]:
        return [len(self.x)]


class Plot(BaseModel):
    title: str
    xlabel: str
    ylabel: str
    series: list[Series]


class Surface(BaseModel):
    title: str
    xlabel: str
    ylabel: str
    zlabel: str
    x: list[FiniteFloat]
    y: list[FiniteFloat]
    z: list[list[FiniteFloat]]
    points: list[Series]

    @computed_field
    @property
    def shape(self) -> list[int]:
        return [len(self.y), len(self.x)]


class ModelFigure(BaseModel):
    model_id: str
    dataset_id: str
    dataset_version: int
    parameters: ModelPlot
    columns: list[Column]
    plot: Plot | Surface
    warnings: list[str]


class Front(BaseModel):
    dataset_id: str
    parameters: Pareto
    columns: list[Column]
    plot: Plot
    hypervolume: Plot | None
    warnings: list[str]


class History(BaseModel):
    study_id: str
    revision: int
    direction: Literal["maximize", "minimize"]
    plot: Plot
    warnings: list[str]
