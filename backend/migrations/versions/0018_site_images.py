"""Site photos: stored_files gets a 'site_image' purpose, for drone photos and screenshots traced
under a roof layout. Satellite imagery is never stored; the design keeps only its pin.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-01
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE stored_files DROP CONSTRAINT IF EXISTS stored_files_purpose_check;
        ALTER TABLE stored_files ADD CONSTRAINT stored_files_purpose_check
            CHECK (purpose IN ('datasheet','product_image','catalogue_import','branding_logo',
                               'site_image'));
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE stored_files DROP CONSTRAINT stored_files_purpose_check;
        ALTER TABLE stored_files ADD CONSTRAINT stored_files_purpose_check
            CHECK (purpose IN ('datasheet','product_image','catalogue_import','branding_logo'));
        """
    )
