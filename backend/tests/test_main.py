from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from app import main
from app.config import settings
from app.main import app
from app.retrieval.retriever import get_retriever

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


def test_the_search_is_set_up_once_and_closed_at_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = Mock(dispose=AsyncMock())
    create_engine, load_model = Mock(return_value=engine), Mock(return_value="model")
    monkeypatch.setattr(main, "create_admin_client", AsyncMock())
    monkeypatch.setattr(main, "create_search_engine", create_engine)
    monkeypatch.setattr(main, "load_model", load_model)

    with capture_logs() as logs, TestClient(app) as client:
        for _ in range(2):
            assert client.get("/health").status_code == 200
        retriever = get_retriever(Mock(app=app))
        assert (retriever._engine, retriever._model) == (engine, "model")
        engine.dispose.assert_not_awaited()

    create_engine.assert_called_once_with()
    load_model.assert_called_once_with()
    engine.dispose.assert_awaited_once_with()
    (loaded,) = [each for each in logs if each["event"] == "embedding_model_loaded"]
    assert loaded["seconds"] >= 0
