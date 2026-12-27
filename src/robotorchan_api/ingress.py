"""Bound HTTP bodies before FastAPI parses JSON or spools multipart files."""

import json
import math
from http import HTTPStatus
from typing import Any

from pydantic import BaseModel
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class Error(BaseModel):
    """Safe error envelope."""

    code: str
    message: str
    path: str | None
    request_id: str


def failure(request: Request, status: int, path: str | None = None) -> JSONResponse:
    """Return stable HTTP codes without echoing input or exceptions."""
    reason = HTTPStatus(status)
    error = Error(
        code=reason.name.lower(),
        message=reason.phrase,
        path=path,
        request_id=request.state.request_id,
    )
    return JSONResponse(error.model_dump(), status_code=status)


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


def validate_json(raw: bytes | str) -> None:
    """Enforce UTF-8, unambiguous keys, finite numbers and at most 32 containers."""
    root = json.loads(
        raw.decode("utf-8") if isinstance(raw, bytes) else raw, object_pairs_hook=unique
    )

    def check(value: Any, depth: int) -> None:
        if isinstance(value, (list, dict)):
            if depth >= 32:
                raise ValueError("Excessive nesting")
            if isinstance(value, dict):
                for key in value:
                    key.encode()
                value = value.values()
            for child in value:
                check(child, depth + 1)
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Non-finite value")
        elif isinstance(value, str):
            value.encode()

    check(root, 0)


class BodyLimit:
    """Read once up to the per-request limit and replay the bounded body."""

    def __init__(self, app: ASGIApp, limit: int) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("method") not in ("POST", "PATCH", "PUT"):
            return await self.app(scope, receive, send)

        request = Request(scope)
        data = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(data) + len(chunk) > self.limit:
                return await failure(request, 413)(scope, receive, send)
            data.extend(chunk)
            if not message.get("more_body"):
                break
        media = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if data and (not media or media == "application/json" or media.endswith("+json")):
            try:
                validate_json(bytes(data))
            except (ValueError, RecursionError):
                return await failure(request, 422)(scope, receive, send)
        pending = True

        async def replay() -> Message:
            nonlocal pending
            if pending:
                pending = False
                return {"type": "http.request", "body": bytes(data), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
