"""Authenticated plot data prepared by public native APIs in the inference process."""

import warnings
from typing import Any, Callable, TypeVar

from fastapi import APIRouter, Query

from . import model_native as native
from .acquisition_native import construct
from .datasets import Column, ResourceError, parse
from .model_contracts import BINARY, MULTI_FIDELITY, REGRESSION, Spec, Trained
from .models import Worker
from .outputs import trained_version
from .plot_contracts import (
    AcquisitionPlot,
    Front,
    Grid,
    History,
    ModelFigure,
    ModelPlot,
    Pareto,
    Parity,
    Probability,
)
from .studies import load
from .study_native import Snapshot

T = TypeVar("T")


def prepare(worker: Worker, operation: Callable[..., T], *args: Any) -> T:
    """Bound concurrent visualization, acquisition evaluation and prediction together."""
    if not native.installed():
        raise ResourceError(503)
    if not worker.slots.acquire(False):
        raise ResourceError(429)
    try:
        return worker.pool.submit(operation, *args).result()
    except Exception:
        raise ResourceError(503) from None
    finally:
        worker.slots.release()


def validate_model(spec: Spec, body: ModelPlot) -> None:
    if (spec.type == BINARY) != isinstance(body, Probability):
        raise ResourceError(422)
    if isinstance(body, AcquisitionPlot) and (
        spec.type != REGRESSION or spec.columns[-1].role != "target"
    ):
        raise ResourceError(422)
    if isinstance(body, Grid):
        ranges = {a.name: (a.lower, a.upper) for a in body.axes}
        ranges.update({k: (v, v) for k, v in body.fixed.items()})
        if set(ranges) != set(spec.inputs):
            raise ResourceError(422)
        if spec.type == MULTI_FIDELITY:
            lo, hi = ranges[spec.inputs[-1]]
            if lo < 0 or hi > 1:
                raise ResourceError(422)


def grid_data(model: Any, spec: Spec, body: Grid, targets: list) -> Any:
    """Translate column names to native axis indices in training order."""
    import torch
    from robotorchan import visualization as vis

    dimensions = tuple(spec.inputs.index(a.name) for a in body.axes)
    fixed = {spec.inputs.index(k): v for k, v in body.fixed.items()}
    if isinstance(body, AcquisitionPlot):
        acq = construct(body.acquisition, [model], [targets], body.seed, len(spec.inputs))
    if len(dimensions) == 1:
        axis = body.axes[0]
        dim = dimensions[0]
        grid = vis.make_slice_grid(
            model,
            dimension=dim,
            x_range=(axis.lower, axis.upper),
            step=body.step,
            resolution=body.resolution,
            fixed_features=fixed,
        )
        if isinstance(body, Probability):
            return vis.prepare_class_probability_data(model, grid, dimension=dim)
        if isinstance(body, AcquisitionPlot):
            return vis.prepare_acquisition_data(acq, grid, dimension=dim)
        return vis.prepare_posterior_data(
            model,
            grid,
            dimension=dim,
            show_observations=False,
            observation_noise=body.observation_noise,
        )

    bounds = torch.empty((2, len(spec.inputs)), dtype=torch.float64)
    for i, value in fixed.items():
        bounds[:, i] = value
    for i, axis in zip(dimensions, body.axes, strict=True):
        bounds[0, i], bounds[1, i] = axis.lower, axis.upper
    options = dict(dimensions=dimensions, fixed_values=bounds[0], resolution=body.resolution or 24)
    if isinstance(body, AcquisitionPlot):
        return vis.prepare_acquisition_surface_data(acq, bounds, chunk_size=64, **options)
    if isinstance(body, Probability):
        return vis.prepare_decision_boundary_data(
            model, bounds, class_index=body.class_index, **options
        )
    return vis.prepare_prediction_surface_data(
        model, bounds, statistic=body.statistic, observation_noise=body.observation_noise, **options
    )


def model_data(
    spec: Spec, trained: Trained, state: bytes, x: list, y: list, body: ModelPlot
) -> ModelFigure:
    import torch
    from robotorchan import visualization as vis

    with warnings.catch_warnings(record=True) as notes, torch.no_grad():
        warnings.simplefilter("always")
        model = native.load_model(spec, trained, state, x, y)
        if isinstance(body, Parity):
            pair = vis.prepare_regression_predictions(
                model, torch.tensor(x, dtype=torch.float64), torch.tensor(y, dtype=torch.float64)
            )
            data = vis.prepare_predicted_vs_actual_data(*pair)
        else:
            data = grid_data(model, spec, body, y)
        return ModelFigure(
            model_id=spec.id,
            dataset_id=spec.dataset_id,
            dataset_version=spec.dataset_version,
            columns=spec.columns,
            parameters=body,
            plot=data.to_dict(),
            warnings=native.warning_names(notes),
        )


def front_data(key: str, body: Pareto, columns: list[Column], rows: list) -> Front:
    import torch
    from robotorchan import visualization as vis

    torch.set_num_threads(1)
    with warnings.catch_warnings(record=True) as notes:
        warnings.simplefilter("always")
        values = torch.tensor(rows, dtype=torch.float64)
        feasible = values[:, 2] <= body.constraint.upper if body.constraint else None
        directions = [o.direction for o in body.objectives]
        objectives = values[:, :2]
        plot = vis.prepare_pareto_front_data(
            objectives,
            directions=directions,
            objective_names=[o.name for o in body.objectives],
            feasible=feasible,
        )
        hv = None
        if body.reference_point:
            hv = vis.prepare_hypervolume_data(
                objectives,
                directions=directions,
                reference_point=values.new_tensor(body.reference_point),
                feasible=feasible,
            ).to_dict()
        return Front(
            dataset_id=key,
            parameters=body,
            columns=columns,
            plot=plot.to_dict(),
            hypervolume=hv,
            warnings=native.warning_names(notes),
        )


def history_data(snapshot: Snapshot) -> History:
    import torch
    from robotorchan.configuration import build_component
    from robotorchan.reproducibility import trial_from_record
    from robotorchan.visualization import prepare_study_history_data

    torch.set_num_threads(1)
    study = snapshot.study
    with warnings.catch_warnings(record=True) as notes:
        warnings.simplefilter("always")
        trials = tuple(trial_from_record(t.record.model_dump()) for t in snapshot.trials)
        restored = build_component(study.descriptor, initial_trials=trials)
        data = prepare_study_history_data(restored, direction=study.spec.direction)
        return History(
            study_id=study.id,
            revision=study.revision,
            direction=study.spec.direction,
            plot=data.to_dict(),
            warnings=native.warning_names(notes),
        )


def visualization_router(worker: Worker) -> APIRouter:
    """Serve small version-pinned plots without fitting or mutating resources."""
    router = APIRouter(prefix="/api/v1", tags=["Visualization"])
    store = worker.store

    @router.post("/models/{model_id}/visualizations")
    def model_plot(model_id: str, body: ModelPlot) -> ModelFigure:
        with store.transaction() as db:
            spec, trained, state = trained_version(db, model_id, body.version)
        validate_model(spec, body)
        x, y = native.training_data(store, spec)
        return prepare(worker, model_data, spec, trained, state, x, y, body)

    @router.post("/datasets/{dataset_id}/pareto")
    def pareto(dataset_id: str, body: Pareto) -> Front:
        item, data = store.read(dataset_id, body.version)
        if item.shape[0] > (128 if body.reference_point else 512):
            raise ResourceError(413)
        names = [c.name for c in item.columns]
        indices = []
        requested = [(o.name, "target") for o in body.objectives]
        if body.constraint:
            requested.append((body.constraint.name, "constraint"))
        for name, role in requested:
            if name not in names:
                raise ResourceError(422)
            index = names.index(name)
            col = item.columns[index]
            if col.role != role or col.dtype == "string":
                raise ResourceError(422)
            indices.append(index)
        rows = [[row[i] for i in indices] for row in parse(data, item.columns, store.settings)]
        if any(isinstance(v, int) and abs(v) > 2**53 for row in rows for v in row):
            raise ResourceError(422)
        return prepare(
            worker, front_data, dataset_id, body, [item.columns[i] for i in indices], rows
        )

    @router.get("/studies/{study_id}/history")
    def history(study_id: str, revision: int = Query(ge=0, le=256)) -> History:
        with store.transaction() as db:
            snapshot = load(db, study_id)
        if snapshot.study.revision != revision or not any(
            t.record.state == "COMPLETE" for t in snapshot.trials
        ):
            raise ResourceError(409)
        return prepare(worker, history_data, snapshot)

    return router
