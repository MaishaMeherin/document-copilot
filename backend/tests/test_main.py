from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_cors_allows_only_configured_origins() -> None:
    allowed = settings.allowed_origins[0]
    response = client.get("/health", headers={"Origin": allowed})
    assert response.headers["access-control-allow-origin"] == allowed

    response = client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in response.headers
