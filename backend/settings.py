"""Typed settings shared by the API and the background worker."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Literal, get_type_hints

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent / ".env"
DATA_DIR = ENV_FILE.parents[1] / "data"
ENV_PREFIX = "TUTOGEN_"


def load_development_env() -> None:
    """Called by entry points only; an existing environment value takes priority."""
    load_dotenv(ENV_FILE, override=False)


def allowed_origins_from_env(env: Mapping[str, str] = os.environ) -> tuple[str, ...]:
    origins = env.get("TUTOGEN_ALLOWED_ORIGINS", "http://localhost:5173")
    return tuple(origin.strip() for origin in origins.split(",") if origin.strip())


@dataclass(frozen=True)
class RecordingConfig:
    """Each field can be set with `TUTOGEN_<FIELD>`, e.g. `TUTOGEN_UPLOAD_DIR`."""

    upload_dir: Path = DATA_DIR / "uploads"
    max_upload_bytes: int = 1_000_000_000
    max_duration_seconds: float = 300
    max_concurrent_uploads: int = 2
    max_stored_bytes: int = 10_000_000_000
    min_free_bytes: int = 2_000_000_000
    # Longest wait for the next bytes, then longest wait for the whole body.
    idle_timeout_seconds: float = 30
    upload_timeout_seconds: float = 30 * 60
    probe_timeout_seconds: float = 10
    # For each database operation. Closing a connection that no longer responds
    # can take longer.
    database_timeout_seconds: float = 10

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "RecordingConfig":
        # `field.type` can be a string; the resolved hints are always classes.
        types = get_type_hints(cls)
        values: dict[str, Any] = {}
        for item in fields(cls):
            name = ENV_PREFIX + item.name.upper()
            if name in env:
                try:
                    values[item.name] = types[item.name](env[name])
                except ValueError as error:
                    raise ValueError(f"invalid value for {name}") from error
        return cls(**values)


@dataclass(frozen=True)
class StorageConfig:
    """Object storage backend: explicit local disk or S3-compatible service."""

    backend: Literal["local", "s3"] = "local"
    s3_endpoint: str = ""
    s3_bucket: str = "tutogen"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"
    s3_retention_days: int = 14

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "StorageConfig":
        raw_backend = env.get("TUTOGEN_STORAGE_BACKEND", "").strip().lower()
        backend: Literal["local", "s3"]
        if raw_backend in {"", "local"}:
            backend = "local"
        elif raw_backend == "s3":
            backend = "s3"
        else:
            raise ValueError("invalid value for TUTOGEN_STORAGE_BACKEND")

        raw_retention = env.get("TUTOGEN_S3_RETENTION_DAYS", "14").strip()
        try:
            retention_days = int(raw_retention)
        except ValueError as error:
            raise ValueError("invalid value for TUTOGEN_S3_RETENTION_DAYS") from error
        if retention_days < 0:
            raise ValueError("invalid value for TUTOGEN_S3_RETENTION_DAYS")

        config = cls(
            backend=backend,
            s3_endpoint=env.get("TUTOGEN_S3_ENDPOINT", "").strip().rstrip("/"),
            s3_bucket=env.get("TUTOGEN_S3_BUCKET", "tutogen").strip(),
            s3_access_key=env.get("TUTOGEN_S3_ACCESS_KEY", "").strip(),
            s3_secret_key=env.get("TUTOGEN_S3_SECRET_KEY", "").strip(),
            s3_region=env.get("TUTOGEN_S3_REGION", "us-east-1").strip() or "us-east-1",
            s3_retention_days=retention_days,
        )
        if config.backend == "s3":
            missing = [
                name
                for name, value in (
                    ("TUTOGEN_S3_ENDPOINT", config.s3_endpoint),
                    ("TUTOGEN_S3_BUCKET", config.s3_bucket),
                    ("TUTOGEN_S3_ACCESS_KEY", config.s3_access_key),
                    ("TUTOGEN_S3_SECRET_KEY", config.s3_secret_key),
                )
                if not value
            ]
            if missing:
                raise ValueError(f"missing required S3 settings: {', '.join(missing)}")
        return config


@dataclass(frozen=True)
class Settings:
    recording: RecordingConfig
    artifact_dir: Path
    storage: StorageConfig = field(default_factory=StorageConfig)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        return cls(
            recording=RecordingConfig.from_env(env),
            artifact_dir=Path(env.get("TUTOGEN_ARTIFACT_DIR", DATA_DIR / "artifacts")),
            storage=StorageConfig.from_env(env),
        )
