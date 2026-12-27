"""Transport for static configuration and workflow checks."""

from threading import BoundedSemaphore
from typing import Annotated, Any, Callable, Literal, TypeVar

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from . import configuration as engine
from .catalog import catalog
from .resources import Resources

router = APIRouter(prefix="/api/v1", tags=["Configuration"])
_slots = BoundedSemaphore(2)
Result = TypeVar("Result")
Name = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_.-]+$")]


class Input(BaseModel):
    """Reject unknown HTTP fields and type coercions."""

    model_config = ConfigDict(extra="forbid", strict=True)


class DatasetBinding(Input):
    """A dataset reference, without a caller-controlled file or URL."""

    resource: Literal["dataset"]
    id: Name
    version: int = Field(ge=1, le=2**63 - 1)
    columns: list[Annotated[str, Field(min_length=1, max_length=256)]] = Field(
        min_length=1, max_length=1024
    )


class Validation(Input):
    """Portable descriptor and exactly its named bindings."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "descriptor": {
                        "version": 1,
                        "kind": "model",
                        "type": "SingleTaskGP",
                        "params": {"train_X": [[0.0], [1.0]], "train_Y": [[0.0], [1.0]]},
                    }
                }
            ]
        }
    )
    descriptor: dict[str, JsonValue]
    project_id: Name | None = None
    bindings: dict[Name, DatasetBinding] = Field(default_factory=dict, max_length=256)


class Validated(BaseModel):
    """Static validation with optional project-scoped dataset metadata checks."""

    descriptor: dict[str, JsonValue]
    references: list[str]
    digest: str
    resources_checked: bool = False


class Selection(Input):
    """ProblemSpec parameters and optional native component filters."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "problem": {"purpose": "bayesian_optimization", "q": 1},
                    "model": "SingleTaskGP",
                    "acquisition": "qLogExpectedImprovement",
                }
            ]
        }
    )
    problem: dict[str, JsonValue]
    model: Name | None = None
    acquisition: Name | None = None
    optimizer: Name | None = None
    search_strategy: Name | None = None

    @model_validator(mode="after")
    def bounded(self) -> "Selection":
        """Bound batch size and exclude combinatorial wildcard expansion."""
        q = self.problem.get("q", 1)
        if (
            type(q) is not int
            or not 1 <= q <= 1024
            or "auto" in (self.model, self.acquisition, self.optimizer, self.search_strategy)
        ):
            raise ValueError("Invalid selection")
        return self


class Check(Selection):
    """Check one model and acquisition pair."""

    model: Name
    acquisition: Name


class Decision(BaseModel):
    """Static compatibility, including remaining conditions."""

    status: Literal["compatible", "conditional", "incompatible", "unknown"]
    reasons: list[str]
    conditions: list[str]


class Candidate(BaseModel):
    """One unranked native workflow."""

    model_name: str
    acquisition_name: str
    optimizer_name: str | None
    search_strategy_name: str | None
    compatibility: Decision
    rationale: list[str]


def run(operation: Callable[..., Result], **kwargs: Any) -> Result:
    """Keep native errors and client values out of HTTP error messages."""
    if not catalog().available:
        raise HTTPException(503)
    try:
        return operation(**kwargs)
    except ImportError:
        raise HTTPException(503) from None
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise HTTPException(422) from None


@router.post("/configurations/validate")
def validate(body: Validation, request: Request) -> Validated:
    """Validate named bindings and optionally verify saved versions and columns."""
    result = run(engine.validate, descriptor=body.descriptor, bindings=set(body.bindings))
    if body.project_id is not None:
        store: Resources = request.app.state.resources
        store.check_bindings(
            body.project_id, [(b.id, b.version, b.columns) for b in body.bindings.values()]
        )
    return Validated(**result, resources_checked=body.project_id is not None)


@router.post("/compatibility/check")
def check(body: Check) -> Decision:
    """Report the native compatibility decision."""
    return Decision(**run(engine.check, **body.model_dump()))


@router.post("/workflows/recommend")
def recommend(body: Selection) -> list[Candidate]:
    """Enumerate static candidates without performance ranking."""
    if not _slots.acquire(blocking=False):
        raise HTTPException(429)
    try:
        return [Candidate(**item) for item in run(engine.recommend, **body.model_dump())]
    finally:
        _slots.release()
