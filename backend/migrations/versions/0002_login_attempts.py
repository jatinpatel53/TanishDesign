"""Login attempts, used for login rate limiting and security review.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-27
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE login_attempts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            email CITEXT NOT NULL,
            ip_address INET,
            succeeded BOOLEAN NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_login_attempts_email_created ON login_attempts (email, created_at DESC);
        CREATE INDEX ix_login_attempts_ip_created ON login_attempts (ip_address, created_at DESC);
        CREATE INDEX ix_sessions_expires ON sessions (expires_at) WHERE revoked_at IS NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_sessions_expires; DROP TABLE login_attempts;")
