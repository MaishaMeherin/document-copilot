from typing import Annotated

from fastapi import Depends, Request
from supabase import AsyncClient, acreate_client

from app.config import settings


async def create_admin_client() -> AsyncClient:
    """Create a service-role client. It bypasses RLS, so callers must check ownership.

    Never sign a user in with it: that would swap the service role for the user's token.
    """
    return await acreate_client(
        settings.supabase_url, settings.supabase_service_role_key.get_secret_value()
    )


def get_supabase(request: Request) -> AsyncClient:
    return request.app.state.supabase


Supabase = Annotated[AsyncClient, Depends(get_supabase)]
