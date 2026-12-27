"""CSV contracts and bounded conversion for immutable dataset versions."""

import csv
import io
import math
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .settings import Settings


class ResourceError(Exception):
    """Safe failure category for the resource transport."""

    def __init__(self, status: int) -> None:
        self.status = status


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


Name = Annotated[str, Field(min_length=1, max_length=160)]
Version = Annotated[int, Field(ge=1, le=2**63 - 1)]


class ProjectInput(Strict):
    name: Name
    description: str = Field(default="", max_length=2048)


class ProjectPatch(Strict):
    version: Version
    name: Name | None = None
    description: str | None = Field(default=None, max_length=2048)


class Project(ProjectInput):
    id: str
    version: Version
    created_at: str
    updated_at: str


class Column(Strict):
    name: Name
    dtype: Literal["float64", "int64", "string"] = "float64"
    role: Literal["input", "target", "constraint", "metadata"] = "input"
    unit: str | None = Field(default=None, max_length=64)


class Upload(Strict):
    name: Name
    columns: list[Column] = Field(min_length=1)
    provenance: str = Field(default="upload", max_length=512)


class Artifact(BaseModel):
    id: str
    dataset_id: str
    project_id: str
    version: int
    size: int
    checksum: str
    provenance: str
    kind: Literal["dataset"] = "dataset"
    media_type: Literal["text/csv"] = "text/csv"
    schema_version: Literal[1] = 1


class Dataset(Upload):
    id: str
    project_id: str
    version: int
    created_at: str
    artifact_id: str
    checksum: str
    size: int
    shape: list[int]
    missing_policy: Literal["reject"] = "reject"

    def artifact(self) -> Artifact:
        """Derive artifact metadata from its unique owning version."""
        return Artifact(
            id=self.artifact_id,
            dataset_id=self.id,
            project_id=self.project_id,
            version=self.version,
            size=self.size,
            checksum=self.checksum,
            provenance=self.provenance,
        )


Cell = int | float | str


class Preview(BaseModel):
    version: int
    columns: list[Column]
    total: int
    offset: int
    rows: list[list[Cell]]


def convert(value: str, column: Column) -> Cell:
    if not value.strip() or "\x00" in value:
        raise ValueError
    if column.dtype == "string":
        return value
    if column.dtype == "int64":
        if not re.fullmatch(r"[+-]?[0-9]+", value):
            raise ValueError
        number = int(value)
        if not -(2**63) <= number < 2**63:
            raise ValueError
        return number
    real = float(value)
    if not math.isfinite(real):
        raise ValueError
    return real


def parse(data: bytes, columns: list[Column], settings: Settings) -> list[list[Cell]]:
    """Require a unique matching CSV header, rectangular rows and finite numeric cells."""
    names = [c.name for c in columns]
    if len(names) > settings.max_columns:
        raise ResourceError(413)
    try:
        reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        if len(set(names)) != len(names) or next(reader, None) != names:
            raise ValueError
        rows = []
        for row in reader:
            if (
                len(rows) >= settings.max_rows
                or (len(rows) + 1) * len(columns) > settings.max_cells
            ):
                raise ResourceError(413)
            rows.append([convert(value, col) for value, col in zip(row, columns, strict=True)])
        if not rows:
            raise ValueError
        return rows
    except (ValueError, csv.Error, OverflowError):
        raise ResourceError(422) from None
