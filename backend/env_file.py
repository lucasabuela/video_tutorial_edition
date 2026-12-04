"""Loads `backend/.env`, which is only used for development."""

from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent / ".env"


def load_env_file() -> None:
    """Sets the variables that are missing from the environment.

    Only entry points call this function: the API and Alembic. Tests turn it
    off with `PYTHON_DOTENV_DISABLED`, so they never use the development database.
    """
    load_dotenv(ENV_FILE, override=False)
