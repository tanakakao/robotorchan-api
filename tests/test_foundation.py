"""Local service integration checks."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
import pytest

from robotorchan_api import create_app, storage
from robotorchan_api.settings import Settings


def test_service(tmp_path: Path) -> None:
    asyncio.run(exercise(Settings(data_dir=tmp_path)))


async def exercise(settings: Settings) -> None:
    app = create_app(settings)
    token = settings.token.get_secret_value()

    @app.get("/bad")
    def bad(value: int) -> None:
        raise RuntimeError(token)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
        ) as client,
    ):
        assert (await client.get("/readyz")).status_code == 200
        for name in ("swagger-ui-bundle.js", "swagger-ui.css"):
            assert name in (await client.get("/docs")).text
            assert len((await client.get("/assets/" + name)).raise_for_status().content) > 1000
        assert (await client.get("/openapi.json")).json()["paths"]["/api/v1/info"]["get"][
            "security"
        ]
        auth = {"Authorization": "Bearer " + token}
        info = (await client.get("/api/v1/info", headers=auth)).raise_for_status().json()
        assert info["api_version"] == app.version
        catalog = (
            (await client.get("/api/v1/catalog/operations", headers=auth)).raise_for_status().json()
        )
        assert info["adapters"] == sorted({op["adapter_id"] for op in catalog if op["available"]})
        if info["engine_version"]:
            assert "robotorchan" in info["adapters"]
        ids = set()
        for url, headers, status in [
            ("/api/v1/info", {}, 401),
            ("/api/v1/info", {"Authorization": "Bearer wrong"}, 401),
            ("/api/v1/info", {**auth, "Origin": "http://localhost:9000"}, 403),
            ("/healthz", {"Host": "localhost.example"}, 400),
            ("/unknown", {}, 404),
            ("/bad?value=invalid", {}, 422),
            ("/bad?value=1", {}, 500),
        ]:
            response = await client.get(url, headers=headers)
            assert response.status_code == status
            assert response.json()["request_id"] == response.headers["x-request-id"]
            assert token not in response.text and "invalid" not in response.text
            ids.add(response.headers["x-request-id"])
        assert len(ids) == 7
        (settings.data_dir / "metadata.sqlite3").unlink()
        assert (await client.get("/readyz")).status_code == 503
        assert (await client.get("/healthz")).status_code == 200


def test_migration(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    storage.migrate(path)
    storage.migrate(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT version FROM migrations").fetchall() == [
            (1,),
            (2,),
            (3,),
            (4,),
            (5,),
            (6,),
            (7,),
            (8,),
            (9,),
        ]
        db.execute("PRAGMA user_version=10")
        with pytest.raises(ValueError):
            storage.migrate(path)
        assert db.execute("PRAGMA user_version").fetchone() == (10,)
    assert not storage.ready(path)
