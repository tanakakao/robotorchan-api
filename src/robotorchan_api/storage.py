"""SQLite schema management."""

import sqlite3
from contextlib import closing
from pathlib import Path


def migrate(path: Path) -> None:
    """Initialize an empty database atomically and reject incompatible schemas."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("Refusing database symlink")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            if db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                raise ValueError("Unrecognized database")
            db.execute(
                "CREATE TABLE migrations(version INTEGER PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            db.execute("INSERT INTO migrations(version) VALUES (1)")
            db.execute("PRAGMA user_version = 1")
        elif version != 1 or not db.execute("SELECT 1 FROM migrations WHERE version=1").fetchone():
            raise ValueError("Unsupported schema")


def ready(path: Path) -> bool:
    """Probe the existing file without recreating missing storage."""
    if path.is_symlink():
        return False
    try:
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
        ) as db:
            return db.execute("PRAGMA user_version").fetchone() == (1,) and db.execute(
                "SELECT version FROM migrations WHERE version=1"
            ).fetchone() == (1,)
    except (sqlite3.Error, OSError):
        return False
