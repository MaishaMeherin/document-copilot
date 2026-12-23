from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from supabase import AuthApiError

from app.database.supabase import Supabase

# Responds with 401 by itself when the header is missing or is not a bearer token.
bearer = HTTPBearer()


@dataclass(frozen=True)
class AuthenticatedUser:
    id: UUID
    email: str


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)], supabase: Supabase
) -> AuthenticatedUser:
    try:
        response = await supabase.auth.get_user(credentials.credentials)
    except AuthApiError as error:
        # Supabase answers 403 for a malformed or expired token. Anything else is its own failure.
        if error.status not in (401, 403):
            raise
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    return AuthenticatedUser(id=UUID(response.user.id), email=response.user.email)


CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
