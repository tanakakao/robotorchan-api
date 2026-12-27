"""Exercise versioned resource operations through authenticated HTTP."""

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from hashlib import sha256
from pathlib import Path

import httpx

from robotorchan_api import create_app, storage
from robotorchan_api.settings import Settings

CSV = b"x,y\n1,2\n3,4\n"
META = {
    "name": "experiment",
    "columns": [{"name": "x", "unit": "m"}, {"name": "y", "dtype": "int64", "role": "target"}],
}


@asynccontextmanager
async def session(root: Path) -> AsyncIterator[httpx.AsyncClient]:
    cfg = Settings(data_dir=root, max_body_bytes=2048, max_rows=2, max_columns=3)
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost/api/v1/"
        ) as client,
    ):
        assert (await client.get("projects")).status_code == 401
        client.headers["Authorization"] = "Bearer " + cfg.token.get_secret_value()
        yield client


async def upload(
    client: httpx.AsyncClient,
    url: str,
    data: bytes = CSV,
    name: str = "test.csv",
    metadata: dict = META,
) -> httpx.Response:
    return await client.post(
        url, files={"file": (name, data, "text/csv")}, data={"metadata": json.dumps(metadata)}
    )


def test_lifecycle(tmp_path: Path) -> None:
    asyncio.run(lifecycle(tmp_path))


async def lifecycle(root: Path) -> None:
    async with session(root) as c:
        project = (await c.post("projects", json={"name": "demo"})).raise_for_status().json()
        url = "projects/" + project["id"]
        assert (await c.get(url)).json() == project
        patch = {"version": 1, "name": "updated"}
        assert (await c.patch(url, json=patch)).json()["version"] == 2
        assert (await c.patch(url, json=patch)).status_code == 409
        assert (await c.get("projects?limit=1")).json()[0]["name"] == "updated"
        collection = url + "/datasets"
        first = (await upload(c, collection)).raise_for_status().json()
        assert first["checksum"] == sha256(CSV).hexdigest()
        assert first["shape"] == [2, 2] and first["columns"][0]["unit"] == "m"
        assert (await c.delete(url + "?version=2")).status_code == 409
        dataset = "datasets/" + first["id"]
        second = (await c.post("projects", json={"name": "other"})).json()
        revise = f"/{dataset}/versions?version=1"
        assert (await upload(c, "projects/" + second["id"] + revise)).status_code == 404
        changed = b"x,y\n10,20\n"
        results = await asyncio.gather(*(upload(c, url + revise, changed) for _ in range(2)))
        assert sorted(r.status_code for r in results) == [201, 409]
        assert (await c.get(collection)).json()[0]["version"] == 2
        assert (await c.get(dataset + "?version=1")).json() == first
        assert (await c.get(dataset + "?version=3")).status_code == 404
        assert (await c.get(dataset + "/preview?version=1&limit=1&offset=1")).json()["rows"] == [
            [3.0, 4]
        ]
        assert (await c.get(dataset + "/preview?limit=101")).status_code == 422
        artifact = "artifacts/" + first["artifact_id"]
        assert (await c.get(artifact)).json()["dataset_id"] == first["id"]
        assert (await c.get(artifact + "/content")).content == CSV
        assert (await c.get(dataset + "/export?version=1")).content == CSV
        assert (await c.delete(dataset + "?version=1")).status_code == 409
    async with session(root) as c:
        assert (await c.get(dataset + "/export")).content == changed
        assert (await c.delete(dataset + "?version=2")).status_code == 204
        assert (await c.get(artifact)).status_code == 404
        assert (await c.delete(url + "?version=2")).status_code == 204
        assert not list((root / "artifacts").iterdir())


def test_rejections(tmp_path: Path) -> None:
    asyncio.run(reject(tmp_path))


async def reject(root: Path) -> None:
    async with session(root) as c:
        key = (await c.post("projects", json={"name": "test"})).json()["id"]
        url = f"projects/{key}/datasets"
        for name in ("../escape.csv", "/tmp/escape.csv", "..\\escape.csv", "x.pkl"):
            assert (await upload(c, url, name=name)).status_code == 422
        for value in (
            b"x,y\n1,\n",
            b"x,y\nNaN,2",
            b"x,y\ninf,2",
            b"x,y\n1",
            b"x,x\n1,2",
            b"x,y\n1,2.5",
            b"\xff",
        ):
            assert (await upload(c, url, value)).status_code == 422
        for value in (b"z" * 3000, CSV + b"1,2\n"):
            assert (await upload(c, url, value)).status_code == 413
        assert (await c.get(url)).json() == []
        assert not list((root / "artifacts").iterdir())
        entry = (await upload(c, url)).json()
        path = next((root / "artifacts").iterdir())
        path.write_bytes(CSV.replace(b"3", b"5"))
        assert (await c.get(f"datasets/{entry['id']}/preview")).status_code == 503
        path.unlink()
        assert (await c.get(f"artifacts/{entry['artifact_id']}/content")).status_code == 503
        orphan = path.with_name(path.name[:33] + "0" * 32 + ".csv")
        orphan.write_bytes(CSV)
        other = path.with_name("other.csv")
        other.write_bytes(CSV)
    async with session(root):
        assert not orphan.exists() and other.exists()


def test_upgrade(tmp_path: Path) -> None:
    database = tmp_path / "metadata.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute(
            "CREATE TABLE migrations(version INTEGER PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        db.execute("INSERT INTO migrations VALUES (1,'original')")
        db.execute("PRAGMA user_version=1")
    storage.migrate(database)
    assert storage.ready(database)
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT applied_at FROM migrations WHERE version=1").fetchone() == (
            "original",
        )


def test_scoped_bindings(tmp_path: Path) -> None:
    asyncio.run(scoped(tmp_path))


async def scoped(root: Path) -> None:
    from importlib.util import find_spec

    async with session(root) as c:
        project = (await c.post("projects", json={"name": "demo"})).json()["id"]
        other = (await c.post("projects", json={"name": "other"})).json()["id"]
        entry = (await upload(c, f"projects/{project}/datasets")).raise_for_status().json()
        body = {
            "project_id": project,
            "descriptor": {
                "version": 1,
                "kind": "model",
                "type": "SingleTaskGP",
                "params": {"train_X": {"$ref": "X"}, "train_Y": {"$ref": "Y"}},
            },
            "bindings": {
                k: {"resource": "dataset", "id": entry["id"], "version": 1, "columns": [k.lower()]}
                for k in ("X", "Y")
            },
        }
        url = "configurations/validate"
        response = await c.post(url, json=body)
        if find_spec("robotorchan") is None:
            assert response.status_code == 503
            return
        assert response.raise_for_status().json()["resources_checked"] is True
        assert (await c.post(url, json={**body, "project_id": other})).status_code == 404
        body["bindings"]["X"]["columns"] = ["unknown"]
        assert (await c.post(url, json=body)).status_code == 422


def test_failed_write(tmp_path: Path, monkeypatch) -> None:
    from robotorchan_api import resources

    def fail(fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(resources.os, "fsync", fail)
    asyncio.run(failed_write(tmp_path))


async def failed_write(root: Path) -> None:
    async with session(root) as c:
        key = (await c.post("projects", json={"name": "demo"})).json()["id"]
        url = f"projects/{key}/datasets"
        assert (await upload(c, url)).status_code == 503
        assert (await c.get(url)).json() == []
    async with session(root):
        assert not list((root / "artifacts").iterdir())


def test_preserve_previous_version(tmp_path: Path, monkeypatch) -> None:
    import pytest

    from robotorchan_api import resources
    from robotorchan_api.datasets import ResourceError, Upload

    store = resources.Resources(Settings(data_dir=tmp_path))
    storage.migrate(store.database)
    store.recover()
    from robotorchan_api.datasets import ProjectInput

    project = store.create(ProjectInput(name="example"))
    body = Upload.model_validate(META)
    first = store.save(project.id, body, CSV)

    def fail(fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(resources.os, "fsync", fail)
    with pytest.raises(ResourceError) as failure:
        store.save(project.id, body, CSV, first.id, 1)
    assert failure.value.status == 503
    store.recover()
    assert store.read(first.id) == (first, CSV)
    assert len(list(store.directory.iterdir())) == 1


def test_experiment_boundaries(tmp_path: Path) -> None:
    asyncio.run(experiment_boundaries(tmp_path))


async def experiment_boundaries(root: Path) -> None:
    async with session(root) as c:
        project = (await c.post("projects", json={"name": "results"})).json()["id"]
        for path in ("models", "experiments"):
            url = f"projects/{project}/{path}"
            assert (await c.get(url)).json() == []
            assert (await c.get(url + "?limit=101")).status_code == 422
            assert (await c.get(f"projects/unknown/{path}")).status_code == 404
        for url in ("experiments/unknown/export", "models/unknown/export?version=1"):
            assert (
                await c.get(url, headers={"Authorization": "Bearer invalid"})
            ).status_code == 401
            assert (await c.get(url)).status_code == 404
        assert (await c.delete("models/unknown")).status_code == 404
        item = (await upload(c, f"projects/{project}/datasets")).json()
        with closing(sqlite3.connect(root / "metadata.sqlite3")) as db, db:
            db.execute(
                "UPDATE datasets SET metadata=?", (json.dumps(item | {"project_id": "other"}),)
            )
        assert (await c.get(f"artifacts/{item['artifact_id']}/content")).status_code == 503
