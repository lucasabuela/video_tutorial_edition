"""Run by Alembic for each command that uses the database or the tables."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from backend.database.engine import database_url
from backend.database.models import Base
from backend.settings import load_development_env

load_development_env()

# Set only on the command line. Otherwise, the caller keeps its own logging.
if context.config.cmd_opts is not None and context.config.config_file_name:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)


def run_offline() -> None:
    """Prints the SQL instead of running it (`--sql`)."""
    context.configure(
        url=database_url(), target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    engine = create_engine(
        database_url(), poolclass=pool.NullPool, connect_args={"connect_timeout": 5}
    )
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
