"""Exercise pinned Stage 0 public contracts in the separate CPU audit environment."""

from typing import get_args

import torch
from robotorchan import configuration, discovery, reproducibility, workflow


def main() -> None:
    """Print native coverage and check one deterministic descriptor."""
    torch.manual_seed(0)
    for kind in get_args(discovery.ComponentKind):
        coverage = discovery.configuration_coverage(kind)
        print(kind, {k: len(v) for k, v in coverage.items() if isinstance(v, list)})
    config = {
        "version": 1,
        "kind": "model",
        "type": "SingleTaskGP",
        "params": {"train_X": [[0.0], [0.5], [1.0]], "train_Y": [[0.0], [1.0], [0.0]]},
    }
    validated = configuration.validate_config(config)
    assert configuration.configuration_schema("model", "SingleTaskGP")
    assert reproducibility.configuration_digest(config) == reproducibility.configuration_digest(
        validated
    )
    model = configuration.build_component(validated)
    assert model.train_inputs[0].dtype == torch.float64
    assert model.train_inputs[0].device.type == "cpu"
    assert model.train_targets.shape == (3,)
    spec = workflow.ProblemSpec(purpose="bayesian_optimization", q=1)
    result = workflow.check_compatibility(
        spec, model="SingleTaskGP", acquisition="qLogExpectedImprovement"
    )
    assert result.status == workflow.SelectionStatus.CONDITIONAL
    print(result)


if __name__ == "__main__":
    main()
