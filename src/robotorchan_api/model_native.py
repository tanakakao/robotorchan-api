"""Allowlisted CPU operations in the spawned worker. No Python object deserialization."""

import io
import json
import warnings
from hashlib import sha256
from importlib.metadata import distribution, version
from typing import Any

from .datasets import ResourceError, parse
from .model_contracts import BINARY, Classification, Predict, Regression, Spec, Trained
from .resources import Resources


def environment() -> dict[str, str]:
    """Dependency identities used for strict state restoration."""
    source = json.loads(distribution("robotorchan").read_text("direct_url.json") or "{}")
    revision = source.get("vcs_info", {}).get("commit_id")
    if revision != "10cd0a796b4585e8de81405e16e70f77b3d5be48":
        raise ImportError("Install the pinned engine")
    return {"revision": revision} | {
        name: version(name)
        for name in (
            "robotorchan",
            "botorch",
            "gpytorch",
            "torch",
            "numpy",
            "scipy",
            "linear_operator",
        )
    }


def installed() -> bool:
    """Check for a revision-identifiable runtime without importing Torch at startup."""
    try:
        environment()
    except (ImportError, ValueError, OSError):
        return False
    return True


def training_data(store: Resources, spec: Spec) -> tuple[list, list]:
    """Read the exact columns used at registration and verify the original artifact."""
    item, data = store.read(spec.dataset_id, spec.dataset_version)
    if item.project_id != spec.project_id or item.checksum != spec.dataset_checksum:
        raise ResourceError(409)
    rows = parse(data, item.columns, store.settings)
    names = [c.name for c in item.columns]
    indices = [names.index(name) for name in spec.inputs]
    target = names.index(spec.target)
    return [[row[i] for i in indices] for row in rows], [[row[target]] for row in rows]


def build(spec: Spec, seed: int, x: list, y: list) -> Any:
    """Construct only the public Stage 0 model with server-owned tensors."""
    import torch
    from robotorchan.configuration import build_component

    torch.set_num_threads(1)
    torch.manual_seed(seed)
    labels = torch.int64 if spec.type == BINARY else torch.float64
    return build_component(
        spec.descriptor,
        references={"X": torch.tensor(x, dtype=torch.float64), "Y": torch.tensor(y, dtype=labels)},
    )


def restore(model: Any, data: bytes) -> None:
    """Load numeric arrays only, including likelihood and transform buffers."""
    import numpy as np
    import torch

    with np.load(io.BytesIO(data), allow_pickle=False) as archive:
        expected = model.state_dict()
        if sorted(archive.files) != sorted(expected):
            raise ValueError("Invalid state fields")
        tensors = {}
        for key, reference in expected.items():
            tensor = torch.from_numpy(archive[key])
            if tensor.shape != reference.shape or tensor.dtype != reference.dtype:
                raise ValueError("Invalid state layout")
            tensors[key] = tensor
        model.load_state_dict(tensors, strict=True)
    model.eval()


def evaluate(model: Any, binary: bool, points: list, noise: bool) -> dict:
    import torch

    x = torch.tensor(points, dtype=torch.float64)
    with torch.no_grad():
        if binary:
            probs = model.predict_proba(x)
            if (
                probs.shape != (len(points), 2)
                or not torch.isfinite(probs).all()
                or (probs < 0).any()
                or (probs > 1).any()
                or not torch.allclose(probs.sum(-1), torch.ones_like(probs[:, 0]))
            ):
                raise ValueError("Invalid probabilities")
            return {"probabilities": probs.tolist()}
        posterior = model.posterior(x, observation_noise=noise)
        mean, var = posterior.mean, posterior.variance
        if (
            mean.shape != (len(points), 1)
            or mean.shape != var.shape
            or not torch.isfinite(mean).all()
            or not torch.isfinite(var).all()
            or (var < 0).any()
        ):
            raise ValueError("Invalid posterior")
        return {"mean": mean.tolist(), "variance": var.tolist(), "observation_noise": noise}


def warning_names(records: list) -> list[str]:
    return sorted({record.category.__name__ for record in records})


def train(spec: Spec, seed: int, x: list, y: list) -> tuple[bytes, list[str]]:
    """Require a successful native fit and an equivalent round trip before publication."""
    import numpy as np
    import torch

    binary = spec.type == BINARY
    with warnings.catch_warnings(record=True) as records:
        warnings.simplefilter("always")
        model = build(spec, seed, x, y)
        if binary:
            model.fit(epochs=60)
        else:
            model.fit(optimizer_kwargs={"options": {"maxiter": 100}})
        model.eval()
        if any(not torch.isfinite(p).all() for p in model.parameters()):
            raise ValueError("Nonfinite parameters")
        before = evaluate(model, binary, x[:8], False)
        buffer = io.BytesIO()
        np.savez(buffer, **{k: v.detach().cpu().numpy() for k, v in model.state_dict().items()})
        data = buffer.getvalue()
        rebuilt = build(spec, seed, x, y)
        restore(rebuilt, data)
        after = evaluate(rebuilt, binary, x[:8], False)
        for key in before:
            np.testing.assert_allclose(after[key], before[key], rtol=1e-6, atol=1e-8)
        return data, warning_names(records)


def load_model(spec: Spec, trained: Trained, data: bytes, x: list, y: list) -> Any:
    """Restore only verified versions against the original dataset."""
    from robotorchan.reproducibility import configuration_digest

    if (
        configuration_digest(spec.descriptor) != trained.descriptor_digest
        or environment() != trained.environment
        or sha256(data).hexdigest() != trained.checksum
        or trained.dataset_checksum != spec.dataset_checksum
        or trained.descriptor_digest != spec.digest
        or trained.model_id != spec.id
    ):
        raise ValueError("State mismatch")
    model = build(spec, trained.seed, x, y)
    restore(model, data)
    return model


def predict(
    spec: Spec, trained: Trained, data: bytes, x: list, y: list, body: Predict
) -> Regression | Classification:
    """Rebuild from pinned observations and private checksummed state."""
    with warnings.catch_warnings(record=True) as records:
        warnings.simplefilter("always")
        model = load_model(spec, trained, data, x, y)
        values = evaluate(model, spec.type == BINARY, body.points, body.observation_noise)
        result = Classification if spec.type == BINARY else Regression
        return result(version=trained.version, warnings=warning_names(records), **values)
