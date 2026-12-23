from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import settings
from app.database.models import Base

if context.config.config_file_name is not None:
    fileConfig(context.config.config_file_name)

# Used directly, not through alembic.ini, where a "%" in the password would break parsing.
DATABASE_URL = settings.database_url.get_secret_value()


def include_object(
    obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    """Stop autogenerate from dropping the hand-written foreign key to Supabase's auth.users."""
    return not (
        type_ == "foreign_key_constraint" and reflected and obj.referred_table.schema == "auth"
    )


def run_migrations_offline() -> None:
    """Print the SQL without connecting (`alembic upgrade head --sql`)."""
    context.configure(
        url=DATABASE_URL,
        target_metadata=Base.metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(DATABASE_URL, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
