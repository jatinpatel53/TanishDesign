"""Stored files: metadata for datasheets, product images and import files kept in Cloud Storage.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-27
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE stored_files (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            purpose TEXT NOT NULL
                CHECK (purpose IN ('datasheet','product_image','catalogue_import')),
            object_key TEXT NOT NULL UNIQUE,
            original_filename TEXT NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 255),
            content_type TEXT NOT NULL,
            size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','ready','rejected')),
            md5_base64 TEXT,
            crc32c_base64 TEXT,
            rejection_reason TEXT,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            verified_at TIMESTAMPTZ,
            UNIQUE (id, organization_id),  -- target for tenant-safe composite FKs
            CHECK (status <> 'ready' OR (verified_at IS NOT NULL AND crc32c_base64 IS NOT NULL))
        );
        CREATE INDEX ix_stored_files_org_created ON stored_files (organization_id, created_at DESC);
        CREATE INDEX ix_stored_files_pending ON stored_files (created_at) WHERE status = 'pending';
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE stored_files;")
