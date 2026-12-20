import pytest

from sqlintellect.config import Settings


@pytest.fixture
def settings() -> Settings:
    """Settings that never read a real .env, so tests are hermetic."""
    return Settings(_env_file=None, db_admin_password="a", db_ro_password="r")  # type: ignore[call-arg]
