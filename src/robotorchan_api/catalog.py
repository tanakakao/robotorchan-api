"""Read-only projection of the installed Stage 0 public contracts."""

from functools import lru_cache
from typing import Any, get_args
from urllib.parse import quote

from pydantic import BaseModel

from .model_contracts import SUPPORTED
from .model_native import installed
from .optimization_contracts import VERIFIED_ACQUISITIONS


class Catalog(BaseModel):
    """Discovery and configuration have different scopes."""

    available: bool
    discovery_kinds: list[str]
    configuration_kinds: list[str]


class Component(BaseModel):
    """Availability describes metadata resolution, never numerical execution."""

    kind: str
    name: str
    canonical_name: str | None
    aliases: list[str]
    configuration_status: str
    resolution_status: str
    available: bool
    schema_url: str | None
    runtime_verified: bool = False


class Detail(Component):
    """Preserve the complete native discovery record when one exists."""

    discovery: dict[str, Any] | None


@lru_cache(maxsize=1)
def catalog() -> Catalog:
    """Load optional modules only on the first authenticated catalog request."""
    try:
        from robotorchan import configuration, discovery
    except ImportError:
        return Catalog(available=False, discovery_kinds=[], configuration_kinds=[])
    return Catalog(
        available=True,
        discovery_kinds=list(get_args(discovery.ComponentKind)),
        configuration_kinds=list(configuration.list_configuration_kinds()),
    )


@lru_cache(maxsize=64)
def components(kind: str) -> dict[str, Detail]:
    """Index only names returned by the engine, including configuration-only entries."""
    from robotorchan import configuration, discovery

    root = catalog()
    names = set(discovery.list_components(kind)) if kind in root.discovery_kinds else set()
    direct = (
        set(configuration.list_configurable_components(kind))
        if kind in root.configuration_kinds
        else set()
    )
    verified = {
        "model": SUPPORTED,
        "acquisition": VERIFIED_ACQUISITIONS,
        "optimizer": ("botorch", "sobol"),
    }.get(kind, ())
    entries = {}
    for name in sorted(names | direct):
        native = discovery.describe_component(kind, name) if name in names else None
        canonical = native["canonical_name"] if native else name
        target = name if name in direct else canonical
        resolution = native["resolution_status"] if native else "configuration_only"
        url = None
        if target in direct:
            url = f"/api/v1/catalog/{quote(kind, safe='')}/{quote(target, safe='')}/schema"
        entries[name] = Detail(
            kind=kind,
            name=name,
            canonical_name=canonical,
            aliases=native["aliases"] if native else [],
            configuration_status=native["configuration_status"] if native else "supported",
            resolution_status=resolution,
            available=resolution == "resolved",
            schema_url=url,
            runtime_verified=name in verified and resolution == "resolved" and installed(),
            discovery=native,
        )
    return entries


def schema(kind: str, name: str) -> dict[str, Any]:
    """Export the native descriptor schema without caching its large shared definitions."""
    from robotorchan.configuration import configuration_schema

    return configuration_schema(kind, name)
