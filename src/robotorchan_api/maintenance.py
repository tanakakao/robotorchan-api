"""Single-owner local workspaces and offline, non-overwriting snapshots."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from filelock import FileLock

from . import storage
from .resources import Resources
from .settings import Settings


@contextmanager
def exclusive(root: Path) -> Iterator[None]:
    """Prevent concurrent recovery, dispatch or backups on a local disk."""
    if root.is_symlink():
        raise ValueError("Linked workspace")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = root / ".service.lock"
    if lock.is_symlink() or (lock.exists() and (not lock.is_file() or lock.stat().st_nlink != 1)):
        raise ValueError("Invalid workspace lock")
    with FileLock(str(lock), timeout=0):
        if (root / ".incomplete").exists():
            raise ValueError("Incomplete backup")
        yield


def verify(db: sqlite3.Connection) -> None:
    """Check database structure and immutable binary contents."""
    if (
        db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("Inconsistent database")
    storage.verify(db)
    for query in (
        "SELECT checksum,payload FROM outputs",
        "SELECT json_extract(metadata,'$.checksum'),state FROM trained",
    ):
        for checksum, blob in db.execute(query):
            if sha256(blob).hexdigest() != checksum:
                raise ValueError("Damaged output")


def backup(root: Path, destination: Path) -> None:
    """Copy only trusted service data. A failed copy cannot be served."""
    if not root.is_dir() or root.resolve() in destination.resolve().parents:
        raise ValueError("Use separate directories")
    store = Resources(Settings(data_dir=root))
    with exclusive(root):
        if not storage.ready(store.database):
            raise ValueError("Expected a current database")
        with closing(
            sqlite3.connect(store.database.resolve().as_uri() + "?mode=ro", uri=True)
        ) as source:
            verify(source)
            if (
                source.execute("SELECT 1 FROM active_jobs LIMIT 1").fetchone()
                or source.execute(
                    "SELECT 1 FROM workflow_runs WHERE status IN ('running','cancel_requested') LIMIT 1"
                ).fetchone()
            ):
                raise ValueError("Finish or cancel outstanding jobs first")
            destination.mkdir(mode=0o700)
            with exclusive(destination):
                marker = destination / ".incomplete"
                marker.touch(exist_ok=False)
                files = destination / "artifacts"
                files.mkdir()
                with closing(sqlite3.connect(destination / "metadata.sqlite3")) as target:
                    source.backup(target)
                    verify(target)
                for (key,) in source.execute("SELECT artifact_id FROM datasets"):
                    item, data = store.read(key, artifact=True)
                    path = files / store.path(source, key).name
                    with path.open("xb") as stream:
                        stream.write(data)
                    if sha256(path.read_bytes()).hexdigest() != item.checksum:
                        raise ValueError("Copy failed")
                marker.unlink()
