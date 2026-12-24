"""Direct database connection, for what the Supabase client cannot do.

That is searching the filings, and saving to several tables in one transaction.
"""

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import settings


def create_search_engine() -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        # Supabase may close idle connections, so test each one before reusing it.
        pool_pre_ping=True,
    )


def get_engine(request: Request) -> AsyncEngine:
    return request.app.state.engine


Engine = Annotated[AsyncEngine, Depends(get_engine)]
