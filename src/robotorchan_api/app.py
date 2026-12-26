"""HTTP application factory."""

from importlib.metadata import version
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware


class Health(BaseModel):
    """Process liveness only."""

    status: Literal["ok"]


def create_app() -> FastAPI:
    """Create a local API without initializing numerical dependencies."""
    app = FastAPI(
        title="robotorchan-api", version=version("robotorchan-api"), docs_url=None, redoc_url=None
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/healthz")
    def health() -> Health:
        """Report whether this process can respond."""
        return Health(status="ok")

    return app
