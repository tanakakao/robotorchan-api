"""Local access boundary, offline backups and recovery on installed wheels."""

import asyncio
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from test_models import server
from test_resources import CSV, META

from robotorchan_api import create_app, storage
from robotorchan_api.maintenance import backup, exclusive
from robotorchan_api.settings import Settings


def test_boundary(tmp_path: Path) -> None:
    asyncio.run(boundary(Settings(data_dir=tmp_path, max_body_bytes=512)))


async def boundary(settings: Settings) -> None:
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://localhost:8000"
        ) as c,
    ):
        path = "/api/v1/projects"
        for route, methods in app.openapi()["paths"].items():
            if route.startswith("/api/"):
                assert all(method["security"] for method in methods.values())

        async def unread():
            raise AssertionError("Unauthenticated upload read")
            yield b""

        assert (await c.post(path, content=unread())).status_code == 401
        token = "Bearer " + settings.token.get_secret_value()
        for name, value, status in (
            ("authorization", token, 401),
            ("host", "localhost:8000", 400),
            ("origin", "http://localhost:8000", 403),
        ):
            headers = [
                ("host", "localhost:8000"),
                ("origin", "http://localhost:8000"),
                ("authorization", token),
                (name, value),
            ]
            assert (await c.get(path, headers=headers)).status_code == status
        c.headers["Authorization"] = token
        for headers in (
            [("Content-Type", "application/json"), ("Content-Type", "text/plain")],
            [("Content-Encoding", "gzip")],
            [("Content-Encoding", "identity"), ("Content-Encoding", "gzip")],
        ):
            assert (await c.post(path, headers=headers, content=b"{}")).status_code == 400
        assert (await c.get(path, headers={"Host": "localhost:65536"})).status_code == 400
        assert (await c.get(path, headers={"Origin": "http://localhost:8000"})).status_code == 200
        denial = await c.options(
            path, headers={"Origin": "null", "Access-Control-Request-Method": "POST"}
        )
        assert denial.status_code == 403 and "access-control-allow-origin" not in denial.headers
        for raw in (
            b'{"name":"a","name":"b"}',
            b'{"name":NaN}',
            b'{"name":1e999}',
            b"[" * 33 + b"]" * 33,
            b'{"private-field":1,"name":"n"}',
            b'{"name":"\\ud800"}',
            b"{",
            b"\xff",
        ):
            response = await c.post(path, content=raw, headers={"content-type": "application/json"})
            assert response.status_code == 422
            assert response.headers["x-content-type-options"] == "nosniff"
            assert "private-field" not in response.text
        assert (await c.post(path, content=b"a" * 513)).status_code == 413
        assert (await c.get(path)).json() == []
        project = (await c.post(path, json={"name": "ok"})).json()
        result = await c.post(
            path + "/" + project["id"] + "/datasets",
            files={"file": ("sample.csv", CSV)},
            data={"metadata": json.dumps(META)[:-1] + ',"name":"duplicate"}'},
        )
        assert result.status_code == 422


def snapshot(root: Path, dest: Path) -> int:
    return subprocess.run(
        ["robotorchan-api", "backup", "--data-dir", str(root), "--destination", str(dest)],
        timeout=30,
    ).returncode


def test_backup(tmp_path: Path) -> None:
    root = tmp_path / "source"
    dest = tmp_path / "snapshot"
    with server(root) as c:
        project = c.post("projects", json={"name": "sample"}).json()["id"]
        item = (
            c.post(
                f"projects/{project}/datasets",
                files={"file": ("test.csv", CSV)},
                data={"metadata": json.dumps(META)},
            )
            .raise_for_status()
            .json()
        )
        old = c.headers["Authorization"]
        assert snapshot(root, dest) == 2
        assert not dest.exists()
    (root / "private.txt").write_text("unrelated")
    assert snapshot(root, dest) == 0
    assert not (dest / "private.txt").exists()
    assert snapshot(root, dest) == 2
    restored = tmp_path / "restored"
    backup(dest, restored)
    with server(restored) as c:
        assert c.get("projects", headers={"Authorization": old}).status_code == 401
        assert c.get(f"datasets/{item['id']}/export?version=1").content == CSV
    next((root / "artifacts").glob("*.csv")).write_bytes(b"corrupt")
    broken = tmp_path / "damaged"
    assert snapshot(root, broken) == 2
    with pytest.raises(ValueError), exclusive(broken):
        pytest.fail("Incomplete copy opened")


def test_storage_upgrade_and_pending(tmp_path: Path) -> None:
    root = tmp_path / "source"
    path = root / "metadata.sqlite3"
    storage.migrate(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
        DROP TABLE workflow_runs;
        DROP TABLE workflows;
        DELETE FROM migrations WHERE version=9;
        PRAGMA user_version=8;
        INSERT INTO projects VALUES ('p','old','',1,'t','t');
        INSERT INTO studies VALUES ('s','p','{}');
        INSERT INTO executions(id,kind) VALUES ('q','study_requests');
        INSERT INTO study_requests VALUES ('q','s',NULL,'d','ask','queued',0,'t',NULL,NULL);
        """)
    storage.migrate(path)
    assert storage.ready(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT id FROM active_jobs").fetchall() == [("q",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    with pytest.raises(ValueError, match="jobs"):
        backup(root, tmp_path / "pending")


def test_linked_workspace(tmp_path: Path) -> None:
    link = tmp_path / "linked"
    try:
        link.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable")
    with pytest.raises(ValueError), exclusive(link):
        pytest.fail("Linked directory opened")
