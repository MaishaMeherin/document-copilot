import pytest
from sqlalchemy import create_engine, text

from app.config import settings


@pytest.mark.integration
def test_sqlalchemy_connects() -> None:
    engine = create_engine(settings.database_url.get_secret_value())
    with engine.connect() as connection:
        assert connection.execute(text("select 1")).scalar_one() == 1
    engine.dispose()
