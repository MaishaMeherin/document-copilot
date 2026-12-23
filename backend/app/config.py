from pathlib import Path
from typing import Annotated

from pydantic import Field, PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        # A blank value such as "GROQ_API_KEY=" counts as missing.
        env_ignore_empty=True,
        # Validation errors otherwise print the other settings, secrets included.
        hide_input_in_errors=True,
    )

    supabase_url: str
    supabase_anon_key: str
    supabase_service_role_key: SecretStr

    database_url: SecretStr

    groq_api_key: SecretStr
    groq_model: str

    embedding_model: str
    embedding_dimensions: PositiveInt

    # NoDecode stops pydantic-settings from parsing the value as JSON.
    allowed_origins: Annotated[list[str], NoDecode, Field(min_length=1)]

    @field_validator("database_url")
    @classmethod
    def select_psycopg_driver(cls, value: SecretStr) -> SecretStr:
        # SQLAlchemy reads plain "postgresql://" as psycopg2, which is not installed.
        scheme, separator, rest = value.get_secret_value().partition("://")
        if not separator or scheme not in ("postgresql", "postgresql+psycopg"):
            raise ValueError("must start with postgresql://")
        return SecretStr(f"postgresql+psycopg://{rest}")

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


settings = Settings()
