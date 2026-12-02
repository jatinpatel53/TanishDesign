"""Restrict hosted platform-owner access to one active account.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-02
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF (
                SELECT count(*)
                FROM platform_admins
                WHERE role = 'platform_owner' AND revoked_at IS NULL
            ) > 1 THEN
                RAISE EXCEPTION
                    'Multiple active platform owners exist; revoke all but the designated '
                    'owner before upgrading';
            END IF;
        END $$;
        CREATE UNIQUE INDEX uq_platform_admins_one_active_owner
            ON platform_admins ((role))
            WHERE role = 'platform_owner' AND revoked_at IS NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX uq_platform_admins_one_active_owner")
