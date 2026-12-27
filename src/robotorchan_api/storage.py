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
        elif (
            version not in (1, 2, 3, 4, 5)
            or not db.execute("SELECT 1 FROM migrations WHERE version=1").fetchone()
        ):
            raise ValueError("Unsupported schema")

        if version < 2:
            db.execute("""CREATE TABLE projects(
                id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                version INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            db.execute("""CREATE TABLE datasets(
                id TEXT NOT NULL, version INTEGER NOT NULL,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
                artifact_id TEXT UNIQUE NOT NULL, metadata TEXT NOT NULL,
                PRIMARY KEY(id,version))""")
            db.execute("CREATE INDEX dataset_owner ON datasets(project_id,id,version)")
            db.execute("CREATE TABLE artifact_namespace (prefix TEXT PRIMARY KEY)")
            db.execute("INSERT INTO artifact_namespace VALUES (lower(hex(randomblob(16))))")
            db.execute("INSERT INTO migrations(version) VALUES (2)")
            db.execute("PRAGMA user_version = 2")
        if version < 3:
            db.execute("""CREATE TABLE models(
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                dataset_id TEXT NOT NULL, dataset_version INTEGER NOT NULL,
                spec TEXT NOT NULL, FOREIGN KEY(dataset_id,dataset_version)
                REFERENCES datasets(id,version) ON DELETE RESTRICT)""")
            db.execute("""CREATE TABLE jobs(
                id TEXT PRIMARY KEY, model_id TEXT NOT NULL REFERENCES models(id),
                request_key TEXT UNIQUE NOT NULL, digest TEXT NOT NULL, status TEXT NOT NULL,
                seed INTEGER NOT NULL, created_at TEXT NOT NULL, error TEXT)""")
            db.execute("""CREATE TABLE trained(
                model_id TEXT NOT NULL REFERENCES models(id), version INTEGER NOT NULL,
                job_id TEXT UNIQUE NOT NULL REFERENCES jobs(id), artifact_id TEXT UNIQUE NOT NULL,
                metadata TEXT NOT NULL, state BLOB NOT NULL, PRIMARY KEY(model_id,version))""")
            db.execute("INSERT INTO migrations(version) VALUES (3)")
            db.execute("PRAGMA user_version = 3")
        if version < 4:
            db.execute("""CREATE TABLE optimizations(
                job_id TEXT PRIMARY KEY REFERENCES jobs(id), request TEXT NOT NULL, result TEXT)""")
            db.execute("INSERT INTO migrations(version) VALUES (4)")
            db.execute("PRAGMA user_version=4")
        if version < 5:
            db.execute("""CREATE TABLE studies(
              id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
              snapshot TEXT NOT NULL)""")
            db.execute("""CREATE TABLE study_requests(
              id TEXT PRIMARY KEY, study_id TEXT NOT NULL REFERENCES studies(id),
              request_key TEXT UNIQUE, digest TEXT NOT NULL, operation TEXT NOT NULL,
              status TEXT NOT NULL, revision INTEGER NOT NULL, created_at TEXT NOT NULL,
              result TEXT, error TEXT)""")
            db.execute("CREATE INDEX active_study ON study_requests(study_id,status)")
            db.execute("INSERT INTO migrations(version) VALUES (5)")
            db.execute("PRAGMA user_version=5")
        verify(db)


def verify(db: sqlite3.Connection) -> None:
    """Require the complete migration history and the resource tables."""
    if db.execute("SELECT version FROM migrations ORDER BY version").fetchall() != [
        (1,),
        (2,),
        (3,),
        (4,),
        (5,),
    ]:
        raise ValueError("Incomplete migration history")
    db.execute("SELECT id,project_id,snapshot FROM studies LIMIT 0")
    db.execute("SELECT study_id,status,revision,result FROM study_requests LIMIT 0")
    db.execute("SELECT model_id,version,artifact_id,state FROM trained LIMIT 0")
    db.execute("SELECT id,spec FROM models LIMIT 0")
    db.execute("SELECT job_id,request,result FROM optimizations LIMIT 0")
    db.execute("SELECT id,status FROM jobs LIMIT 0")
    db.execute("SELECT id,name,description,version,created_at,updated_at FROM projects LIMIT 0")
    db.execute("SELECT id,version,project_id,artifact_id,metadata FROM datasets LIMIT 0")
    if (
        db.execute("SELECT count(*) FROM artifact_namespace WHERE length(prefix)=32").fetchone()[0]
        != 1
    ):
        raise ValueError("Missing artifact namespace")


def ready(path: Path) -> bool:
    """Probe the existing file without recreating missing storage."""
    if path.is_symlink():
        return False
    try:
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
        ) as db:
            verify(db)
            return db.execute("PRAGMA user_version").fetchone() == (5,)
    except (sqlite3.Error, OSError, ValueError):
        return False
