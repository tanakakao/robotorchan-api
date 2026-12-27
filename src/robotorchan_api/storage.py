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
            version not in (1, 2, 3, 4, 5, 6, 7, 8, 9)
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
        if version < 6:
            db.execute("""CREATE TABLE executions(
                seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('jobs','study_requests')),
                started_at TEXT, heartbeat_at TEXT, finished_at TEXT)""")
            for table in ("jobs", "study_requests"):
                db.execute(f"""CREATE TRIGGER finish_{table} AFTER UPDATE OF status ON {table}
                    WHEN NEW.status IN ('succeeded','failed','cancelled','interrupted')
                    BEGIN UPDATE executions SET finished_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=NEW.id; END""")
                db.execute(
                    f"""INSERT INTO executions(id,kind)
                    SELECT id,? FROM {table} WHERE status IN ('queued','running') ORDER BY rowid""",
                    (table,),
                )
            db.execute("""CREATE VIEW active_jobs AS
                SELECT id,status FROM jobs WHERE status IN ('queued','running','cancel_requested')
                UNION ALL SELECT id,status FROM study_requests
                WHERE status IN ('queued','running','cancel_requested')""")
            db.execute("CREATE INDEX job_status ON jobs(status)")
            db.execute("CREATE INDEX request_status ON study_requests(status)")
            db.execute("INSERT INTO migrations(version) VALUES (6)")
            db.execute("PRAGMA user_version=6")
        if version < 7:
            from .outputs import capture

            db.execute(
                """CREATE TABLE outputs(id TEXT PRIMARY KEY,checksum TEXT NOT NULL,payload BLOB NOT NULL)"""
            )
            db.execute("""CREATE VIEW experiment_history AS
              SELECT j.id,m.project_id,j.model_id AS resource_id,
                CASE WHEN o.job_id IS NULL THEN 'fit' ELSE 'optimize' END AS operation,
                j.created_at,j.status,j.error,j.digest
              FROM jobs j JOIN models m ON j.model_id=m.id
              LEFT JOIN optimizations o ON j.id=o.job_id
              UNION ALL SELECT r.id,s.project_id,r.study_id,r.operation,r.created_at,r.status,r.error,r.digest
              FROM study_requests r JOIN studies s ON s.id=r.study_id""")
            db.row_factory = sqlite3.Row
            for row in db.execute("SELECT id FROM experiment_history WHERE status='succeeded'"):
                capture(db, row[0], legacy=True)
            db.row_factory = None
            db.execute("INSERT INTO migrations(version) VALUES (7)")
            db.execute("PRAGMA user_version=7")
        if version < 8:
            db.execute("""CREATE TABLE runs(
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                operation TEXT NOT NULL, request TEXT NOT NULL, request_key TEXT UNIQUE,
                digest TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL,error TEXT,
                model_id TEXT,model_version INTEGER,
                FOREIGN KEY(model_id,model_version) REFERENCES trained(model_id,version))""")
            db.execute("CREATE INDEX run_status ON runs(status)")
            db.execute("""CREATE TABLE run_datasets(
                run_id TEXT REFERENCES runs(id), dataset_id TEXT, version INTEGER,checksum TEXT NOT NULL,
                PRIMARY KEY(run_id,dataset_id,version),
                FOREIGN KEY(dataset_id,version) REFERENCES datasets(id,version))""")
            db.execute("DROP TRIGGER finish_jobs")
            db.execute("DROP TRIGGER finish_study_requests")
            db.execute("""CREATE TABLE executions_v8(
                seq INTEGER PRIMARY KEY,id TEXT UNIQUE NOT NULL,
                kind TEXT NOT NULL CHECK(kind IN ('jobs','study_requests','runs')),
                started_at TEXT,heartbeat_at TEXT,finished_at TEXT)""")
            db.execute("INSERT INTO executions_v8 SELECT * FROM executions")
            db.execute("DROP TABLE executions")
            db.execute("ALTER TABLE executions_v8 RENAME TO executions")
            for table in ("jobs", "study_requests", "runs"):
                db.execute(f"""CREATE TRIGGER finish_{table} AFTER UPDATE OF status ON {table}
                    WHEN NEW.status IN ('succeeded','failed','cancelled','interrupted')
                    BEGIN UPDATE executions SET finished_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
                    WHERE id=NEW.id; END""")
            db.execute("DROP VIEW active_jobs")
            db.execute("""CREATE VIEW active_jobs AS
                SELECT id,status FROM jobs WHERE status IN ('queued','running','cancel_requested')
                UNION ALL SELECT id,status FROM study_requests WHERE status IN ('queued','running','cancel_requested')
                UNION ALL SELECT id,status FROM runs WHERE status IN ('queued','running','cancel_requested')""")
            db.execute("DROP VIEW experiment_history")
            db.execute("""CREATE VIEW experiment_history AS
              SELECT j.id,m.project_id,j.model_id AS resource_id,
                CASE WHEN o.job_id IS NULL THEN 'fit' ELSE 'optimize' END AS operation,
                j.created_at,j.status,j.error,j.digest
              FROM jobs j JOIN models m ON j.model_id=m.id
              LEFT JOIN optimizations o ON j.id=o.job_id
              UNION ALL SELECT r.id,s.project_id,r.study_id,r.operation,r.created_at,r.status,r.error,r.digest
              FROM study_requests r JOIN studies s ON s.id=r.study_id
              UNION ALL SELECT id,project_id,coalesce(model_id,id),operation,created_at,status,error,digest FROM runs""")
            db.execute("INSERT INTO migrations(version) VALUES (8)")
            db.execute("PRAGMA user_version=8")
        if version < 9:
            db.execute("""CREATE TABLE workflows(
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                definition TEXT NOT NULL)""")
            db.execute("""CREATE TABLE workflow_runs(
                id TEXT PRIMARY KEY, workflow_id TEXT NOT NULL REFERENCES workflows(id),
                request_key TEXT UNIQUE, status TEXT NOT NULL, snapshot TEXT NOT NULL)""")
            db.execute("CREATE INDEX workflow_status ON workflow_runs(status)")
            db.execute("INSERT INTO migrations(version) VALUES (9)")
            db.execute("PRAGMA user_version=9")
        verify(db)


def verify(db: sqlite3.Connection) -> None:
    """Require the complete migration history and the resource tables."""
    if db.execute("SELECT version FROM migrations ORDER BY version").fetchall() != [
        (1,),
        (2,),
        (3,),
        (4,),
        (5,),
        (6,),
        (7,),
        (8,),
        (9,),
    ]:
        raise ValueError("Incomplete migration history")
    db.execute(
        "SELECT checksum,payload,operation FROM outputs JOIN experiment_history USING(id) LIMIT 0"
    )
    db.execute("SELECT seq,kind,heartbeat_at FROM executions JOIN active_jobs USING(id) LIMIT 0")
    db.execute(
        "SELECT snapshot,definition FROM workflow_runs r JOIN workflows w ON r.workflow_id=w.id LIMIT 0"
    )
    db.execute("SELECT run_id,dataset_id,version,checksum FROM run_datasets LIMIT 0")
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
            return db.execute("PRAGMA user_version").fetchone() == (9,)
    except (sqlite3.Error, OSError, ValueError):
        return False
