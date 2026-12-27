"""Per-instance local service configuration."""

from pathlib import Path
from secrets import token_urlsafe

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class Settings(BaseModel):
    """Create a fresh credential for each local server."""

    model_config = ConfigDict(frozen=True)
    data_dir: Path = Path("workspace")
    token: SecretStr = Field(default_factory=lambda: SecretStr(token_urlsafe(32)), min_length=32)
    max_body_bytes: int = Field(default=1048576, ge=1)
    max_rows: int = Field(default=10000, ge=1)
    max_columns: int = Field(default=128, ge=1)
    max_cells: int = Field(default=250000, ge=1)
    max_jobs: int = Field(default=4, ge=1, le=64)
    job_timeout_seconds: int = Field(default=1800, ge=1, le=86400)
    max_training_rows: int = Field(default=512, ge=4, le=2048)
