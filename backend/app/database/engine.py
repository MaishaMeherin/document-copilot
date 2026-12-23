"""Direct database connection for search, which the Supabase client cannot express."""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import settings


def create_search_engine() -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        # Supabase may close idle connections, so test each one before reusing it.
        pool_pre_ping=True,
    )
