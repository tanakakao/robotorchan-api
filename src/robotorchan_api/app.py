"""Local HTTP application factory."""

import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, distribution, version
from pathlib import Path
from secrets import compare_digest
from typing import Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from . import storage
from .catalog_routes import router as catalog_router
from .configuration_routes import router as configuration_router
from .datasets import ResourceError
from .ingress import BodyLimit, Error, failure
from .maintenance import exclusive
from .model_routes import model_router
from .models import Worker
from .operation_contracts import adapters
from .operations import operation_router
from .resource_routes import resource_router
from .resources import Resources
from .settings import Settings
from .studies import study_router
from .visualization import visualization_router
from .workflow_routes import workflow_router


class Health(BaseModel):
    """Process liveness."""

    status: Literal["ok"]


class Info(BaseModel):
    """Installed distribution versions and registered adapters."""

    api_version: str
    engine_version: str | None
    adapters: list[str]


def create_app(settings: Settings | None = None) -> FastAPI:
    """Configure an isolated local service instance."""
    config = settings or Settings()
    database = config.data_dir / "metadata.sqlite3"
    resources = Resources(config)
    worker = Worker(resources)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        with exclusive(config.data_dir):
            storage.migrate(database)
            resources.recover()
            worker.dispatcher.start()
            try:
                yield
            finally:
                await asyncio.to_thread(worker.close)

    app = FastAPI(
        title="robotorchan-api",
        version=version("robotorchan-api"),
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        responses={"default": {"model": Error}},
    )

    app.state.resources = resources
    app.add_middleware(BodyLimit, limit=config.max_body_bytes)

    def authenticated(request: Request) -> bool:
        values = request.headers.getlist("authorization")
        if len(values) != 1:
            return False
        scheme, _, credential = values[0].partition(" ")
        return scheme.lower() == "bearer" and compare_digest(
            credential.encode(), config.token.get_secret_value().encode()
        )

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = uuid4().hex
        host = request.headers.get("host", "")
        origins = request.headers.getlist("origin")
        if (
            len(request.headers.getlist("host")) != 1
            or not re.fullmatch(r"(127\.0\.0\.1|localhost)(:[0-9]{1,5})?", host)
            or (":" in host and not 1 <= int(host.split(":")[1]) <= 65535)
        ):
            response = failure(request, 400)
        elif origins and origins != ["http://" + host]:
            response = failure(request, 403)
        elif request.scope["path"].startswith("/api/") and not authenticated(request):
            response = failure(request, 401)
            response.headers["WWW-Authenticate"] = "Bearer"
        elif (
            len(request.headers.getlist("content-type")) > 1
            or len(request.headers.getlist("content-encoding")) > 1
            or request.headers.get("content-encoding", "identity").lower() != "identity"
        ):
            response = failure(request, 400)
        else:
            try:
                response = await call_next(request)
            except Exception:
                response = failure(request, 500)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ResourceError)
    async def resource_error(request: Request, exc: ResourceError) -> Response:
        return failure(request, exc.status)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        response = failure(request, exc.status_code)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> Response:
        return failure(
            request, 422, str(exc.errors()[0]["loc"][0]) if exc.errors()[0]["loc"] else None
        )

    def authorize(
        credentials: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False)),
    ) -> None:
        if not credentials or not compare_digest(
            credentials.credentials.encode(), config.token.get_secret_value().encode()
        ):
            raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})

    @app.get("/healthz")
    def health() -> Health:
        return Health(status="ok")

    @app.get("/readyz")
    def readiness() -> Health:
        if not worker.dispatcher.thread.is_alive() or not storage.ready(database):
            raise HTTPException(503)
        return Health(status="ok")

    @app.get("/api/v1/info", dependencies=[Depends(authorize)])
    def info() -> Info:
        try:
            engine = version("robotorchan")
        except PackageNotFoundError:
            engine = None
        return Info(
            api_version=app.version,
            engine_version=engine,
            adapters=adapters(),
        )

    @app.get("/docs", include_in_schema=False)
    def docs() -> Response:
        return get_swagger_ui_html(
            openapi_url="/openapi.json",
            title=app.title,
            swagger_js_url="/assets/swagger-ui-bundle.js",
            swagger_css_url="/assets/swagger-ui.css",
            swagger_favicon_url="data:,",
            swagger_ui_parameters={"validatorUrl": None, "queryConfigEnabled": False},
        )

    @app.get("/assets/{name}", include_in_schema=False)
    def asset(name: str) -> Response:
        if name not in {"swagger-ui-bundle.js", "swagger-ui.css"}:
            raise HTTPException(404)
        return FileResponse(
            Path(distribution("swagger-ui-py").locate_file("swagger_ui/static")) / name
        )

    app.include_router(
        operation_router(resources, worker.dispatcher.wake), dependencies=[Depends(authorize)]
    )
    app.include_router(catalog_router, dependencies=[Depends(authorize)])
    app.include_router(configuration_router, dependencies=[Depends(authorize)])
    app.include_router(resource_router(resources), dependencies=[Depends(authorize)])
    app.include_router(
        workflow_router(resources, worker.dispatcher.wake), dependencies=[Depends(authorize)]
    )
    app.include_router(model_router(worker), dependencies=[Depends(authorize)])
    app.include_router(study_router(worker), dependencies=[Depends(authorize)])
    app.include_router(visualization_router(worker), dependencies=[Depends(authorize)])
    return app
