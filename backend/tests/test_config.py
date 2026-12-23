import pytest
from pydantic import ValidationError

from app.config import Settings

ENV = {
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_ANON_KEY": "anon",
    "SUPABASE_SERVICE_ROLE_KEY": "service-role-secret",
    "DATABASE_URL": "postgresql://user:db-secret@localhost:5432/postgres",
    "GROQ_API_KEY": "groq-secret",
    "GROQ_MODEL": "openai/gpt-oss-120b",
    "EMBEDDING_MODEL": "BAAI/bge-small-en-v1.5",
    "EMBEDDING_DIMENSIONS": "384",
    "ALLOWED_ORIGINS": "http://localhost:5173",
}


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)


def load() -> Settings:
    return Settings(_env_file=None)


def test_origins_are_split_on_commas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_ORIGINS", "http://localhost:5173, https://app.example.com,")
    assert load().allowed_origins == ["http://localhost:5173", "https://app.example.com"]


@pytest.mark.parametrize("scheme", ["postgresql", "postgresql+psycopg"])
def test_database_url_selects_psycopg(monkeypatch: pytest.MonkeyPatch, scheme: str) -> None:
    monkeypatch.setenv("DATABASE_URL", f"{scheme}://user:p%40ss@localhost:5432/postgres")
    url = load().database_url.get_secret_value()
    assert url == "postgresql+psycopg://user:p%40ss@localhost:5432/postgres"


def test_other_database_url_fails_without_leaking(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "mysql://user:db-secret@localhost/postgres")
    with pytest.raises(ValidationError, match="must start with postgresql://") as error:
        load()
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("name", ENV)
def test_missing_variable_fails(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)
    with pytest.raises(ValidationError, match=name.lower()):
        load()


@pytest.mark.parametrize("name", ENV)
def test_blank_variable_fails(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(name, "")
    with pytest.raises(ValidationError, match=name.lower()):
        load()


def test_secrets_stay_out_of_errors_and_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "secret" not in repr(load())
    monkeypatch.delenv("GROQ_MODEL")
    with pytest.raises(ValidationError) as error:
        load()
    assert "secret" not in str(error.value)
