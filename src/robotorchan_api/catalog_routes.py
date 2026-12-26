"""Authenticated catalog transport."""

from threading import BoundedSemaphore

from fastapi import APIRouter, HTTPException, Response
from pydantic_core import to_json

from .catalog import Catalog, Component, Detail, catalog, components, schema

_schema_slots = BoundedSemaphore(2)
router = APIRouter(prefix="/api/v1/catalog", tags=["Catalog"])
router.add_api_route("", catalog, methods=["GET"], response_model=Catalog)


def _entries(kind: str) -> dict[str, Detail]:
    root = catalog()
    if not root.available:
        raise HTTPException(503)
    if kind not in root.discovery_kinds + root.configuration_kinds:
        raise HTTPException(404)
    return components(kind)


@router.get("/{kind}", response_model=list[Component])
def listing(kind: str) -> list[Detail]:
    """Return summaries without the potentially large constructor metadata."""
    return list(_entries(kind).values())


@router.get("/{kind}/{name}")
def detail(kind: str, name: str) -> Detail:
    """Look up an exact registered identifier."""
    entry = _entries(kind).get(name)
    if entry is None:
        raise HTTPException(404)
    return entry


@router.get("/{kind}/{name}/schema", response_model=dict)
def descriptor_schema(kind: str, name: str) -> Response:
    """Fetch JSON Schema for a supported name or its alias."""
    entry = detail(kind, name)
    if not entry.schema_url:
        raise HTTPException(404)
    target = entry.canonical_name if entry.configuration_status == "alias_only" else name
    if not target:
        raise HTTPException(404)
    if not _schema_slots.acquire(blocking=False):
        raise HTTPException(429)
    try:
        return Response(to_json(schema(kind, target)), media_type="application/json")
    finally:
        _schema_slots.release()
