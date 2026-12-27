"""Transactional metadata and immutable CSV files managed by one local service."""

import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .datasets import Dataset, Project, ProjectInput, ProjectPatch, ResourceError, Upload, parse
from .settings import Settings


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Resources:
    """Use the database write lock to serialize version changes and orphan collection."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = settings.data_dir / "metadata.sqlite3"
        self.directory = settings.data_dir / "artifacts"

    @contextmanager
    def transaction(self, write: bool = False) -> Iterator[sqlite3.Connection]:
        if self.database.is_symlink():
            raise ResourceError(503)
        try:
            with (
                closing(
                    sqlite3.connect(self.database.resolve().as_uri() + "?mode=rw", uri=True)
                ) as db,
                db,
            ):
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        except sqlite3.IntegrityError:
            raise ResourceError(409) from None
        except (sqlite3.Error, OSError):
            raise ResourceError(503) from None

    def prefix(self, db: sqlite3.Connection) -> str:
        prefix = db.execute("SELECT prefix FROM artifact_namespace").fetchone()[0]
        if (
            not re.fullmatch("[0-9a-f]{32}", prefix)
            or self.directory.is_symlink()
            or self.directory.resolve() != self.database.parent.resolve() / "artifacts"
        ):
            raise ResourceError(503)
        return prefix

    def path(self, db: sqlite3.Connection, identifier: str) -> Path:
        if not re.fullmatch("[0-9a-f]{32}", identifier):
            raise ResourceError(503)
        path = self.directory / f"{self.prefix(db)}-{identifier}.csv"
        if path.is_symlink():
            raise ResourceError(503)
        return path

    def recover(self) -> None:
        """Collect only files in this DB's private namespace after interrupted writes/deletes."""
        with self.transaction(True) as db:
            prefix = self.prefix(db)
            self.directory.mkdir(exist_ok=True)
            for path in self.directory.glob(f"{prefix}-*.csv"):
                key = path.stem[len(prefix) + 1 :]
                if re.fullmatch("[0-9a-f]{32}", key) and path.is_file() and not path.is_symlink():
                    if not db.execute(
                        "SELECT 1 FROM datasets WHERE artifact_id=?", (key,)
                    ).fetchone():
                        path.unlink()

    def projects(self, limit: int, offset: int) -> list[Project]:
        with self.transaction() as db:
            return [
                Project(**row)
                for row in db.execute(
                    "SELECT * FROM projects ORDER BY created_at,id LIMIT ? OFFSET ?",
                    (limit, offset),
                )
            ]

    @staticmethod
    def project(db: sqlite3.Connection, key: str) -> Project:
        row = db.execute("SELECT * FROM projects WHERE id=?", (key,)).fetchone()
        if not row:
            raise ResourceError(404)
        return Project(**row)

    def create(self, body: ProjectInput) -> Project:
        timestamp = now()
        item = Project(
            **body.model_dump(),
            id=uuid4().hex,
            version=1,
            created_at=timestamp,
            updated_at=timestamp,
        )
        with self.transaction(True) as db:
            db.execute(
                "INSERT INTO projects VALUES (:id,:name,:description,:version,:created_at,:updated_at)",
                item.model_dump(),
            )
        return item

    def change(self, key: str, version: int, patch: ProjectPatch | None = None) -> Project:
        with self.transaction(True) as db:
            old = self.project(db, key)
            if old.version != version:
                raise ResourceError(409)
            if patch is None:
                db.execute("DELETE FROM projects WHERE id=?", (key,))
                return old
            changes = patch.model_dump(exclude={"version"}, exclude_none=True)
            if not changes:
                raise ResourceError(422)
            updated = old.model_copy(
                update={**changes, "version": version + 1, "updated_at": now()}
            )
            db.execute(
                "UPDATE projects SET name=:name,description=:description,version=:version,updated_at=:updated_at WHERE id=:id",
                updated.model_dump(),
            )
            return updated

    def datasets(self, project: str, limit: int, offset: int) -> list[Dataset]:
        with self.transaction() as db:
            self.project(db, project)
            rows = db.execute(
                """SELECT metadata FROM datasets d WHERE project_id=? AND version=
                (SELECT MAX(version) FROM datasets WHERE id=d.id) ORDER BY id LIMIT ? OFFSET ?""",
                (project, limit, offset),
            )
            return [Dataset.model_validate_json(row[0]) for row in rows]

    @staticmethod
    def lookup(
        db: sqlite3.Connection, key: str, version: int | None = None, artifact: bool = False
    ) -> Dataset:
        if artifact:
            row = db.execute(
                "SELECT metadata,id,version,project_id,artifact_id FROM datasets WHERE artifact_id=?",
                (key,),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT metadata,id,version,project_id,artifact_id FROM datasets WHERE id=? AND (? IS NULL OR version=?) ORDER BY version DESC LIMIT 1",
                (key, version, version),
            ).fetchone()
        if not row:
            raise ResourceError(404)
        try:
            item = Dataset.model_validate_json(row[0])
        except ValueError:
            raise ResourceError(503) from None
        if (item.id, item.version, item.project_id, item.artifact_id) != tuple(row[1:]):
            raise ResourceError(503)
        return item

    def save(
        self,
        project: str,
        body: Upload,
        data: bytes,
        key: str | None = None,
        expected: int | None = None,
    ) -> Dataset:
        """Publish the immutable bytes before committing their metadata."""
        with self.transaction(True) as db:
            return self.publish(db, project, body, data, key, expected)

    def publish(
        self,
        db: sqlite3.Connection,
        project: str,
        body: Upload,
        data: bytes,
        key: str | None = None,
        expected: int | None = None,
    ) -> Dataset:
        """Join the operation result and versioned sensor CSV in one commit."""
        if len(data) > self.settings.max_body_bytes:
            raise ResourceError(413)
        rows = parse(data, body.columns, self.settings)
        self.project(db, project)
        version = 1
        if key is not None:
            previous = self.lookup(db, key)
            if previous.project_id != project:
                raise ResourceError(404)
            if previous.version != expected:
                raise ResourceError(409)
            version = previous.version + 1
        item = Dataset(
            **body.model_dump(),
            id=key or uuid4().hex,
            project_id=project,
            version=version,
            artifact_id=uuid4().hex,
            created_at=now(),
            size=len(data),
            checksum=sha256(data).hexdigest(),
            shape=[len(rows), len(body.columns)],
        )
        path = self.path(db, item.artifact_id)
        with path.open("xb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        if os.name == "posix":
            # Persist the new directory entry before committing its SQLite reference.
            directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        db.execute(
            "INSERT INTO datasets VALUES (?,?,?,?,?)",
            (item.id, version, project, item.artifact_id, item.model_dump_json()),
        )
        return item

    def read(
        self, key: str, version: int | None = None, artifact: bool = False
    ) -> tuple[Dataset, bytes]:
        with self.transaction() as db:
            item = self.lookup(db, key, version, artifact)
            path = self.path(db, item.artifact_id)
            if not path.is_file() or path.stat().st_size != item.size:
                raise ResourceError(503)
            with path.open("rb") as stream:
                data = stream.read(item.size + 1)
            if sha256(data).hexdigest() != item.checksum:
                raise ResourceError(503)
            return item, data

    def delete(self, key: str, version: int) -> None:
        """Retire all versions together. Startup retries interrupted cleanup."""
        with self.transaction(True) as db:
            if self.lookup(db, key).version != version:
                raise ResourceError(409)
            paths = [
                self.path(db, row[0])
                for row in db.execute("SELECT artifact_id FROM datasets WHERE id=?", (key,))
            ]
            db.execute("DELETE FROM datasets WHERE id=?", (key,))
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue  # Retry under the startup recovery lock.

    def check_bindings(self, project: str, bindings: list[tuple[str, int, list[str]]]) -> None:
        """Check scope and selected columns in one metadata snapshot, without loading tensors."""
        with self.transaction() as db:
            self.project(db, project)
            for key, version, names in bindings:
                item = self.lookup(db, key, version)
                if item.project_id != project:
                    raise ResourceError(404)
                if len(set(names)) != len(names) or not set(names) <= {
                    column.name for column in item.columns
                }:
                    raise ResourceError(422)
