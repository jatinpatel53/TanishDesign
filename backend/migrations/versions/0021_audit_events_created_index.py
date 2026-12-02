"""Index the audit log by time across all companies.

The platform owner's Activity tab lists every company's events newest first
(GET /api/v1/platform/activity). The existing index leads with organization_id, which serves a
company's own log but not the platform-wide one; without this the whole table is sorted on each
page as the log grows.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-02
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX ix_audit_created ON audit_events (created_at DESC, id DESC)")


def downgrade() -> None:
    op.execute("DROP INDEX ix_audit_created")
