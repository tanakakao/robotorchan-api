"""Bounded scalar Study descriptors and portable native trial snapshots."""

from typing import Annotated, Literal, Self
from uuid import uuid4

from pydantic import Field, FiniteFloat, model_validator

from .datasets import Strict
from .resources import now

Variable = Annotated[str, Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,47}$")]
Interval = Annotated[list[FiniteFloat], Field(min_length=2, max_length=2)]


class Inequality(Strict):
    coefficients: dict[Variable, FiniteFloat] = Field(min_length=1, max_length=8)
    rhs: FiniteFloat


class StudyInput(Strict):
    history_model_id: str | None = Field(default=None, pattern="^[0-9a-f]{32}$")
    bounds: dict[Variable, Interval] = Field(min_length=1, max_length=8)
    direction: Literal["maximize", "minimize"] = "maximize"
    inequalities: list[Inequality] = Field(default_factory=list, max_length=8)
    n_initial_trials: int = Field(default=3, ge=2, le=32)
    seed: int = Field(default=0, ge=0, lt=2**31)

    @model_validator(mode="after")
    def validate_space(self) -> Self:
        if any(lo >= hi for lo, hi in self.bounds.values()):
            raise ValueError("Empty interval")
        for rule in self.inequalities:
            if not rule.coefficients.keys() <= self.bounds.keys() or not any(
                rule.coefficients.values()
            ):
                raise ValueError("Invalid linear constraint")
        return self

    def descriptor(self, seed: int) -> dict:
        """Map named physical coordinates to upstream positional constraint indices."""
        params = {
            "search_space": {
                "version": 1,
                "kind": "search_space",
                "type": "SearchSpace",
                "params": {"bounds": self.bounds},
            },
            "direction": self.direction,
            "n_initial_trials": self.n_initial_trials,
            "seed": seed,
            "model": {"type": "SingleTaskGP"},
            "acquisition": {"type": "qLogExpectedImprovement"},
            "optimizer": {"type": "sobol", "params": {"raw_samples": 128, "seed": seed}},
        }
        if self.inequalities:
            names = list(self.bounds)
            rules = [
                {
                    "indices": [names.index(k) for k in rule.coefficients],
                    "coefficients": list(rule.coefficients.values()),
                    "rhs": rule.rhs,
                }
                for rule in self.inequalities
            ]
            params["constraints"] = {
                "version": 1,
                "kind": "constraint",
                "type": "CandidateConstraints",
                "params": {"inequality_constraints": rules},
            }
        return {"version": 1, "kind": "study", "type": "Study", "params": params}


class Record(Strict):
    """Portable scalar fields emitted by the pinned trial_to_record contract."""

    number: int
    params: dict[str, FiniteFloat]
    state: Literal["RUNNING", "COMPLETE", "FAIL"]
    value: FiniteFloat | None
    evaluation_mask: list[str]
    observations: dict[str, FiniteFloat]
    actual_costs: dict[str, FiniteFloat]
    decision_time: FiniteFloat | None
    evaluation_time: FiniteFloat | None
    available_time: FiniteFloat | None
    output_available_times: dict[str, FiniteFloat]


class Trial(Strict):
    id: str
    seed: int | None
    created_at: str
    updated_at: str
    record: Record


class Study(Strict):
    id: str
    project_id: str
    spec: StudyInput
    descriptor: dict
    dataset_checksum: str | None = None
    configuration_digest: str
    revision: int = 0
    pending_trial_id: str | None = None
    restoration: Literal["history_only"] = "history_only"
    created_at: str


class Snapshot(Strict):
    study: Study
    trials: list[Trial] = Field(default_factory=list, max_length=128)


class Ask(Strict):
    revision: int = Field(ge=0, le=256)


class Tell(Ask):
    trial_id: str = Field(pattern="^[0-9a-f]{32}$")
    state: Literal["COMPLETE", "FAIL"] = "COMPLETE"
    value: FiniteFloat | None = None

    @model_validator(mode="after")
    def validate_value(self) -> Self:
        if (self.value is None) != (self.state == "FAIL"):
            raise ValueError("Only COMPLETE requires a value")
        return self


class Change(Strict):
    revision: int
    trial: Trial


def create(project_id: str, spec: StudyInput) -> Snapshot:
    from robotorchan.configuration import build_component
    from robotorchan.reproducibility import configuration_digest

    config = spec.descriptor(spec.seed)
    build_component(config)
    return Snapshot(
        study=Study(
            id=uuid4().hex,
            project_id=project_id,
            spec=spec,
            descriptor=config,
            configuration_digest=configuration_digest(config),
            created_at=now(),
        )
    )


def advance(snapshot: Snapshot, tell: Tell | None = None) -> Change:
    """Reconstruct only the public history. A fresh seed avoids replaying initial draws."""
    from robotorchan.configuration import build_component
    from robotorchan.reproducibility import trial_from_record, trial_to_record
    from robotorchan.study import TrialState

    study = snapshot.study
    seed = (study.spec.seed + len(snapshot.trials)) % 2**31
    if tell is None:
        import torch

        torch.set_num_threads(1)
        torch.manual_seed(seed)
    else:
        seed = snapshot.trials[-1].seed
        if seed is None:
            raise ValueError("Imported observations are final")
    native = build_component(
        study.spec.descriptor(seed),
        initial_trials=tuple(trial_from_record(t.record.model_dump()) for t in snapshot.trials),
    )
    stamp = now()
    if tell is None:
        trial = Trial(
            id=uuid4().hex,
            seed=seed,
            created_at=stamp,
            updated_at=stamp,
            record=trial_to_record(native.ask()),
        )
        snapshot.trials.append(trial)
        study.pending_trial_id = trial.id
    else:
        trial = snapshot.trials[-1]
        updated = native.tell(trial.record.number, tell.value, state=TrialState(tell.state))
        trial.record = Record.model_validate(trial_to_record(updated))
        trial.updated_at = stamp
        study.pending_trial_id = None
    study.revision += 1
    return Change(revision=study.revision, trial=trial)


def import_history(
    snapshot: Snapshot, checksum: str, x: list[list[float]], y: list[list[float]]
) -> None:
    """Validate externally measured points via native Study transitions."""
    from robotorchan.configuration import build_component
    from robotorchan.reproducibility import trial_to_record

    study = snapshot.study
    native = build_component(study.descriptor)
    study.dataset_checksum = checksum
    for point, value in zip(x, y, strict=True):
        trial = native.add_trial(dict(zip(study.spec.bounds, point, strict=True)))
        native.start_trial(trial.number)
        completed = native.tell(trial.number, value[0])
        snapshot.trials.append(
            Trial(
                id=uuid4().hex,
                seed=None,
                created_at=study.created_at,
                updated_at=study.created_at,
                record=trial_to_record(completed),
            )
        )
