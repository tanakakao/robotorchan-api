"""Static operations on Stage 0 contracts. Never resolve client data or fit a model."""

from dataclasses import asdict
from typing import Any

from .catalog import catalog, components


def validate(descriptor: dict[str, Any], bindings: set[str]) -> dict[str, Any]:
    """Normalize registered aliases and check that bindings match external references."""
    from robotorchan import configuration, reproducibility

    kind = descriptor.get("kind")
    name = descriptor.get("type")
    if kind in catalog().discovery_kinds and isinstance(name, str):
        entry = components(kind).get(name)
        if entry and entry.configuration_status == "alias_only":
            descriptor = {**descriptor, "type": entry.canonical_name}
    checked = configuration.validate_config(descriptor)
    refs = reproducibility.reference_names(checked)
    if set(refs) != bindings:
        raise ValueError("Binding mismatch")
    return {
        "descriptor": checked,
        "references": list(refs),
        "digest": reproducibility.configuration_digest(checked),
    }


def problem_spec(params: dict[str, Any]) -> Any:
    """Apply the upstream parameter contract before constructing a problem specification."""
    from robotorchan import configuration, reproducibility, workflow

    checked = configuration.validate_config(
        {"version": 1, "kind": "problem", "type": "ProblemSpec", "params": params}
    )
    if reproducibility.reference_names(checked):
        raise ValueError("Problem fields must be literal")
    return workflow.ProblemSpec(**checked["params"])


def canonical_choices(choices: dict[str, str | None]) -> dict[str, str | None]:
    """Resolve only aliases explicitly identified by Discovery."""
    for kind, name in choices.items():
        if name and kind in catalog().discovery_kinds:
            entry = components(kind).get(name)
            if entry and entry.configuration_status == "alias_only" and entry.canonical_name:
                choices[kind] = entry.canonical_name
    return choices


def check(problem: dict[str, Any], **choices: str | None) -> dict[str, Any]:
    """Preserve native status, reasons and conditions."""
    from robotorchan.workflow import check_compatibility

    return asdict(check_compatibility(problem_spec(problem), **canonical_choices(choices)))


def recommend(problem: dict[str, Any], **choices: str | None) -> list[dict[str, Any]]:
    """Return native candidates in their original order."""
    from robotorchan.workflow import recommend as native_recommend

    return [
        asdict(item)
        for item in native_recommend(problem_spec(problem), **canonical_choices(choices))
    ]
