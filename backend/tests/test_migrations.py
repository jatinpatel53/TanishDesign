"""Gate A: an empty database migrates to head. Uses a separate <TEST_DATABASE_URL>_empty DB."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.conftest import TEST_DATABASE_URL, alembic_upgrade, recreate_database

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def empty_db() -> str:
    url = make_url(TEST_DATABASE_URL)
    return recreate_database(
        url.set(database=f"{url.database}_empty").render_as_string(hide_password=False)
    )


def test_upgrade_head_from_empty(empty_db: str) -> None:
    alembic_upgrade(empty_db)
    eng = create_engine(empty_db)
    with eng.connect() as c:
        tables = set(
            c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")).scalars()
        )
        exts = set(c.execute(text("SELECT extname FROM pg_extension")).scalars())
        rev = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    eng.dispose()
    assert {"organizations", "users", "memberships", "audit_events", "login_attempts"} <= tables
    assert {"pgcrypto", "citext"} <= exts
    assert rev == "0007"


def test_audit_events_are_append_only(empty_db: str) -> None:
    eng = create_engine(empty_db)
    with eng.begin() as c:
        c.execute(text("INSERT INTO audit_events (action, resource_type) VALUES ('test', 'test')"))
    with pytest.raises(Exception, match="append-only"), eng.begin() as c:
        c.execute(text("DELETE FROM audit_events"))
    with pytest.raises(Exception, match="append-only"), eng.begin() as c:
        c.execute(text("UPDATE audit_events SET action = 'x'"))
    eng.dispose()
