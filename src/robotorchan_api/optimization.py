"""Validate versioned acquisition inputs and restore them in the isolated worker."""

import warnings

from . import model_native as native
from .acquisition_native import compute
from .datasets import ResourceError
from .model_contracts import MULTI_FIDELITY, REGRESSION, Spec, Trained
from .optimization_contracts import (
    Design,
    Evaluation,
    Exploration,
    Fidelity,
    Hypervolume,
    Optimization,
    Score,
)
from .outputs import trained_version
from .resources import Resources
from .settings import Settings


def resolve(
    store: Resources, model_id: str, body: Evaluation | Optimization, project: str | None = None
) -> list[tuple[Spec, Trained, bytes]]:
    """Require identical design rows, input order and project for paired models."""
    refs = [(model_id, body.version)]
    other = body.secondary()
    if other:
        refs.append((other.model_id, other.version))
    records = []
    with store.transaction() as db:
        for key, version in refs:
            spec, trained, state = trained_version(db, key, version)
            if project is not None and spec.project_id != project:
                raise ResourceError(404)
            project = spec.project_id
            records.append((spec, trained, state))
    primary = records[0][0]
    acq = body.acquisition
    required = MULTI_FIDELITY if isinstance(acq, Fidelity) else REGRESSION
    if primary.type != required or primary.columns[-1].role != "target":
        raise ResourceError(422)
    if other:
        second = records[1][0]
        if (
            second.type != REGRESSION
            or second.dataset_id != primary.dataset_id
            or second.dataset_version != primary.dataset_version
            or second.inputs != primary.inputs
            or second.target == primary.target
            or (isinstance(acq, Hypervolume) and second.columns[-1].role != "target")
        ):
            raise ResourceError(422)

    points = body.bounds if isinstance(body, Optimization) else body.points
    q = body.q if isinstance(body, Optimization) else len(body.points)
    if isinstance(acq, (Exploration, Fidelity)) and q != 1:
        raise ResourceError(422)
    if isinstance(acq, Design):
        points = points + acq.mc_points
    if isinstance(acq, Fidelity):
        points = points + acq.candidate_set
        if any(not 0 <= point[-1] <= 1 for point in points):
            raise ResourceError(422)
    if any(len(point) != len(primary.inputs) for point in points):
        raise ResourceError(422)
    return records


def execute(settings: dict, model_id: str, body: Evaluation | Optimization) -> Score:
    """Run only validated contracts with the original checksummed observations."""
    store = Resources(Settings(**settings))
    records = resolve(store, model_id, body)
    models = []
    targets = []
    with warnings.catch_warnings(record=True) as notes:
        warnings.simplefilter("always")
        for spec, trained, state in records:
            x, y = native.training_data(store, spec)
            models.append(native.load_model(spec, trained, state, x, y))
            targets.append(y)
        result = compute(body, models, targets, len(records[0][0].inputs))
        result.warnings = native.warning_names(notes)
        return result
