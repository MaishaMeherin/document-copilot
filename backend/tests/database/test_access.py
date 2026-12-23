import httpx
import pytest

from app.config import settings
from app.database.models import Base

PERMISSION_DENIED = "42501"


@pytest.mark.integration
@pytest.mark.parametrize("table", ["alembic_version", *Base.metadata.tables])
def test_anon_key_cannot_read(table: str) -> None:
    response = httpx.get(
        f"{settings.supabase_url.rstrip('/')}/rest/v1/{table}",
        params={"select": "*", "limit": 1},
        headers={"apikey": settings.supabase_anon_key},
    )
    # An empty list would only mean the table has no visible rows, so require a refusal.
    assert response.status_code in (401, 403)
    assert response.json()["code"] == PERMISSION_DENIED
