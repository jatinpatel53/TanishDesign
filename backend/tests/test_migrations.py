"""Gate A: an empty database migrates to head. Uses TEST_DATABASE_URL (dropped and recreated)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.db
BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def empty_db() -> str:
    url = make_url(os.environ["TEST_DATABASE_URL"])
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()
    return url.render_as_string(hide_password=False)


def test_upgrade_head_from_empty(empty_db: str) -> None:
    env = {**os.environ, "DATABASE_URL": empty_db}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True
    )
    eng = create_engine(empty_db)
    with eng.connect() as c:
        tables = set(
            c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")).scalars()
        )
        exts = set(c.execute(text("SELECT extname FROM pg_extension")).scalars())
        rev = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    eng.dispose()
    assert {"organizations", "users", "memberships", "audit_events", "products"} <= tables
    assert {"pgcrypto", "citext"} <= exts
    assert rev == "0001"


def test_audit_events_are_append_only(empty_db: str) -> None:
    eng = create_engine(empty_db)
    with eng.begin() as c:
        cols = set(
            c.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name='audit_events'"
                )
            ).scalars()
        )
    assert "organization_id" in cols
    with eng.begin() as c:
        c.execute(text("INSERT INTO audit_events (action, resource_type) VALUES ('test', 'test')"))
    with pytest.raises(Exception, match="append-only"), eng.begin() as c:
        c.execute(text("DELETE FROM audit_events"))
    with pytest.raises(Exception, match="append-only"), eng.begin() as c:
        c.execute(text("UPDATE audit_events SET action = 'x'"))
    eng.dispose()


def test_readyz_reports_migration(empty_db: str) -> None:
    os.environ["DATABASE_URL"] = empty_db
    from app.core.config import get_settings
    from app.db.session import get_engine

    get_settings.cache_clear()
    get_engine.cache_clear()
    from fastapi.testclient import TestClient

    from app.main import app

    r = TestClient(app).get("/readyz")
    assert r.status_code == 200, r.text
    assert r.json()["checks"] == {"database": "ok", "migration": "0001"}
