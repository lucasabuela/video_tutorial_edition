"""Typed settings shared by the API and the background worker."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, get_type_hints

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


def flag_from_env(name: str, env: Mapping[str, str] = os.environ) -> bool:
    """`bool("false")` is true: only these spellings are accepted."""
    value = env.get(name, "").strip().lower()
    if value in {"", "0", "false", "no"}:
        return False
    if value in {"1", "true", "yes"}:
        return True
    raise ValueError(f"invalid value for {name}")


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
        for field in fields(cls):
            name = ENV_PREFIX + field.name.upper()
            if name in env:
                try:
                    values[field.name] = types[field.name](env[name])
                except ValueError as error:
                    raise ValueError(f"invalid value for {name}") from error
        return cls(**values)


@dataclass(frozen=True)
class Settings:
    recording: RecordingConfig
    artifact_dir: Path
    # Off: only the blurred 7-Zip demonstration (see backend/pilot_fixture.py).
    pilot_accept_any_recording: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        return cls(
            recording=RecordingConfig.from_env(env),
            artifact_dir=Path(env.get("TUTOGEN_ARTIFACT_DIR", DATA_DIR / "artifacts")),
            pilot_accept_any_recording=flag_from_env(
                "TUTOGEN_PILOT_ACCEPT_ANY_RECORDING", env
            ),
        )
