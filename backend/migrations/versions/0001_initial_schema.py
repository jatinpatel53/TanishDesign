"""Initial schema: applies database/INITIAL_SCHEMA.sql (PostgreSQL 16).

Revision ID: 0001
Revises:
Create Date: 2026-11-27
"""

import os
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

_DEFAULT = Path(__file__).resolve().parents[3] / "database" / "INITIAL_SCHEMA.sql"
SCHEMA_SQL = Path(os.environ.get("SCHEMA_SQL_PATH", _DEFAULT))


def upgrade() -> None:
    # Run the script through the raw psycopg cursor with no parameters, so the '%'
    # characters inside PL/pgSQL RAISE messages are not treated as placeholders.
    dbapi_conn = op.get_bind().connection.dbapi_connection
    if dbapi_conn is None:
        raise RuntimeError("no DBAPI connection")
    with dbapi_conn.cursor() as cur:
        cur.execute(SCHEMA_SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    # Baseline migration: there is nothing earlier to return to. Restore from backup instead.
    raise NotImplementedError("0001 is the baseline; downgrade by restoring a backup")
