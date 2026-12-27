"""Single-server SQLite dispatcher with isolated, replaceable spawn children."""

import multiprocessing
import sqlite3
from threading import Event, Thread
from time import monotonic
from typing import Literal

from .datasets import ResourceError, Strict
from .resources import Resources, now

Status = Literal[
    "queued", "running", "cancel_requested", "succeeded", "failed", "cancelled", "interrupted"
]
TABLES = ("jobs", "study_requests", "runs")


class JobState(Strict):
    """Shared execution metadata. A fresh submission has its own attempt count."""

    id: str
    project_id: str
    digest: str
    created_at: str
    status: Status
    attempt: int | None
    error: str | None
    started_at: str | None = None
    heartbeat_at: str | None = None
    finished_at: str | None = None
    progress: None = None
    retryable: bool


def check_namespace(db: sqlite3.Connection, owner: str, key: str | None) -> None:
    """Keep request keys unique across all submission kinds under the write lock."""
    if key is None:
        return
    for table in (*TABLES, "workflow_runs"):
        if (
            table != owner
            and db.execute(f"SELECT 1 FROM {table} WHERE request_key=?", (key,)).fetchone()
        ):
            raise ResourceError(409)


def reserve(db: sqlite3.Connection, key: str, table: str, limit: int) -> None:
    """Reserve in the same write transaction as the operation, before inserting it."""
    if db.execute("SELECT count(*) FROM active_jobs").fetchone()[0] >= limit:
        raise ResourceError(429)
    db.execute("INSERT INTO executions(id,kind) VALUES (?,?)", (key, table))


def details(db: sqlite3.Connection, key: str, status: str) -> dict:
    row = db.execute(
        "SELECT started_at,heartbeat_at,finished_at FROM executions WHERE id=?", (key,)
    ).fetchone()
    attempt = (
        1
        if row and row["started_at"]
        else (0 if row and status in ("queued", "cancelled") else None)
    )
    return dict(row or {}) | {
        "attempt": attempt,
        "retryable": status in ("failed", "interrupted", "cancelled"),
    }


def cancel(db: sqlite3.Connection, table: str, key: str, status: str) -> Status:
    """The first write wins against publication. Do not report an active child as stopped."""
    if status in ("cancel_requested", "cancelled"):
        return status
    if status not in ("queued", "running"):
        raise ResourceError(409)
    new = "cancelled" if status == "queued" else "cancel_requested"
    db.execute(f"UPDATE {table} SET status=? WHERE id=?", (new, key))
    return new


def claim(store: Resources) -> tuple[str, str] | None:
    """Serialize acquisition across dispatchers, with at most one active child."""
    from .workflows import tick

    with store.transaction(True) as db:
        if db.execute("SELECT 1 FROM active_jobs WHERE status!='queued'").fetchone():
            return None
        tick(db, store)
        row = db.execute("""SELECT id,kind FROM active_jobs JOIN executions USING(id)
            WHERE status='queued' ORDER BY seq LIMIT 1""").fetchone()
        if not row:
            return None
        key, table = row
        if table not in TABLES:
            raise ResourceError(503)
        if not db.execute(
            f"UPDATE {table} SET status='running' WHERE id=? AND status='queued'", (key,)
        ).rowcount:
            return None
        stamp = now()
        db.execute(
            "UPDATE executions SET started_at=?,heartbeat_at=? WHERE id=?", (stamp, stamp, key)
        )
        return key, table


def execute(settings: dict, key: str, table: str) -> None:
    """Spawn entry point. Only server-owned handlers are selectable."""
    if table == "runs":
        from .operations import run_operation

        run_operation(settings, key)
    elif table == "jobs":
        from .models import run_worker

        run_worker(settings, key)
    else:
        from .studies import run_ask

        run_ask(settings, key)


class Dispatcher:
    """Recover queued operations, never replay a claimed operation automatically."""

    def __init__(self, store: Resources) -> None:
        self.store = store
        self.stop = Event()
        self.wake = Event()
        self.thread = Thread(target=self.loop, name="job-dispatch", daemon=True)

    def start(self) -> None:
        with self.store.transaction(True) as db:
            for table in TABLES:
                db.execute(
                    f"UPDATE {table} SET status='interrupted',error='server_restart' WHERE status IN ('running','cancel_requested')"
                )
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.wake.set()
        self.thread.join()

    def loop(self) -> None:
        while not self.stop.is_set():
            self.wake.clear()
            try:
                item = claim(self.store)
                if item:
                    self.run(*item)
                    continue
            except ResourceError:
                pass
            self.wake.wait(1)

    def run(self, key: str, table: str) -> None:
        settings = self.store.settings
        process = multiprocessing.get_context("spawn").Process(
            name=f"job-{key}",
            target=execute,
            args=(settings.model_dump(exclude={"token"}), key, table),
        )
        error = "worker_crash"
        deadline = monotonic() + settings.job_timeout_seconds
        cancel_at = None
        try:
            process.start()
            while process.is_alive():
                with self.store.transaction(True) as db:
                    row = db.execute("SELECT status FROM active_jobs WHERE id=?", (key,)).fetchone()
                    if row:
                        db.execute(
                            "UPDATE executions SET heartbeat_at=? WHERE id=?",
                            (now(), key),
                        )
                        if row[0] == "cancel_requested" and cancel_at is None:
                            cancel_at = monotonic() + 2
                if self.stop.is_set():
                    error = "server_shutdown"
                    break
                if monotonic() >= deadline:
                    error = "timeout"
                    break
                if cancel_at is not None and monotonic() >= cancel_at:
                    break
                process.join(0.5)
        except (OSError, RuntimeError, ResourceError):
            error = "worker_unavailable"
        finally:
            if process.pid is not None:
                if process.is_alive():
                    process.terminate()
                    process.join(2)
                    if process.is_alive():
                        process.kill()
                process.join()
            process.close()
        # Only finalize after reaping. A committed result is never overwritten.
        while True:
            try:
                with self.store.transaction(True) as db:
                    db.execute(
                        f"UPDATE {table} SET status='cancelled' WHERE id=? AND status='cancel_requested'",
                        (key,),
                    )
                    db.execute(
                        f"UPDATE {table} SET status='interrupted',error=? WHERE id=? AND status='running'",
                        (error, key),
                    )
                return
            except ResourceError:
                if self.stop.wait(0.5):
                    return
