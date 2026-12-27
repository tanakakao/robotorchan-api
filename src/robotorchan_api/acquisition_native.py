"""Translate verified inputs to native Stage 0 descriptors and optimizer calls."""

from functools import partial
from typing import Any

from .optimization_contracts import (
    Acquisition,
    Candidates,
    Design,
    Evaluation,
    Fidelity,
    Hypervolume,
    Improvement,
    Optimization,
    Score,
)


def descriptor(kind: str, name: str, **params: Any) -> dict:
    return {"version": 1, "kind": kind, "type": name, "params": params}


def construct(acq: Acquisition, models: list, targets: list, seed: int, dimension: int) -> Any:
    """Create a native acquisition using only server-owned runtime references."""
    import torch
    from botorch.acquisition.utils import project_to_target_fidelity
    from botorch.models.model_list_gp_regression import ModelListGP
    from botorch.utils.constraints import get_outcome_constraint_transforms
    from robotorchan.configuration import build_component

    torch.manual_seed(seed)
    refs = {"model": models[0] if len(models) == 1 else ModelListGP(*models)}
    params: dict[str, Any] = {"model": {"$ref": "model"}}
    if isinstance(acq, (Improvement, Hypervolume)):
        params["sampler"] = descriptor(
            "sampler", "SobolQMCNormalSampler", sample_shape=[64], seed=seed
        )
    if isinstance(acq, Improvement):
        sign = 1.0 if acq.direction == "maximize" else -1.0
        params["best_f"] = sign * acq.best_f
        weights = [sign]
        if acq.outcome:
            weights.append(0.0)
            matrix = torch.tensor([[0.0, 1.0]], dtype=torch.float64)
            rhs = torch.tensor([[acq.outcome.upper]], dtype=torch.float64)
            refs["limit"] = get_outcome_constraint_transforms((matrix, rhs))[0]
            params["constraints"] = [{"$ref": "limit"}]
        params["objective"] = descriptor("objective", "LinearMCObjective", weights=weights)
    elif isinstance(acq, Hypervolume):
        params["ref_point"] = acq.ref_point
        params["partitioning"] = descriptor(
            "partitioning",
            "FastNondominatedPartitioning",
            ref_point=acq.ref_point,
            Y=[a + b for a, b in zip(*targets, strict=True)],
        )
    elif isinstance(acq, Design):
        params["mc_points"] = acq.mc_points
    elif isinstance(acq, Fidelity):
        refs["project"] = partial(
            project_to_target_fidelity, target_fidelities={dimension - 1: 1.0}, d=dimension
        )
        cost = descriptor(
            "cost_model",
            "AffineFidelityCostModel",
            fixed_cost=acq.fixed_cost,
            fidelity_weights={str(dimension - 1): acq.fidelity_weight},
        )
        params.update(
            candidate_set=acq.candidate_set,
            project={"$ref": "project"},
            maximize=acq.direction == "maximize",
            cost_aware_utility=descriptor(
                "cost_utility", "InverseCostWeightedUtility", cost_model=cost
            ),
        )
    return build_component(descriptor("acquisition", acq.type, **params), references=refs)


def compute(body: Optimization | Evaluation, models: list, targets: list, dimension: int) -> Score:
    """Return one joint acquisition value, preserving log scales and native signs."""
    import torch
    from robotorchan.optim import optimize_acqf

    acq = construct(body.acquisition, models, targets, body.seed, dimension)
    if isinstance(body, Evaluation):
        with torch.no_grad():
            value = acq(torch.tensor([body.points], dtype=torch.float64))
        return Score(value=value.item(), warnings=[])
    bounds = torch.tensor(body.bounds, dtype=torch.float64)
    constraints = None
    if body.inequality:
        coefficients = torch.tensor(body.inequality.coefficients, dtype=torch.float64)
        indices = coefficients.nonzero().flatten()
        constraints = ((indices, coefficients[indices], body.inequality.rhs),)
    mixed = body.integer_dim
    torch.manual_seed(body.seed)
    points, value = optimize_acqf(
        acq,
        bounds,
        body.q,
        optimizer="botorch",
        num_restarts=body.num_restarts,
        raw_samples=body.raw_samples,
        options={"maxiter": 64, "batch_limit": 4},
        inequality_constraints=constraints,
        integer_dims=None if mixed is None else [mixed],
    )
    if (
        points.shape != (body.q, dimension)
        or not torch.isfinite(points).all()
        or (points < bounds[0]).any()
        or (points > bounds[1]).any()
    ):
        raise ValueError("Invalid candidate")
    if mixed is not None and not points[:, mixed].eq(points[:, mixed].round()).all():
        raise ValueError("Invalid integer")
    if body.inequality and (points @ coefficients < body.inequality.rhs - 1e-6).any():
        raise ValueError("Infeasible candidate")
    return Candidates(candidates=points.tolist(), value=value.item(), warnings=[])
