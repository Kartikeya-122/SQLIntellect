"""Database access. Two engines, two privilege levels, deliberately never mixed."""

from sqlalchemy import Engine, create_engine

from sqlintellect.config import Settings, get_settings


def admin_engine(settings: Settings | None = None) -> Engine:
    """Setup/seed only. The application must never import this."""
    return create_engine((settings or get_settings()).admin_url)


def readonly_engine(settings: Settings | None = None) -> Engine:
    """The only engine used to execute generated SQL (SELECT-only role)."""
    return create_engine((settings or get_settings()).ro_url)
