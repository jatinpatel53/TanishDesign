"""Catalogue imports (staging, preview, publish) and expired uploads.

An import reads one uploaded CSV/XLSX file into staging rows. Nothing touches the catalogue
until the import is published, and publishing creates all ready rows in one transaction, as
draft products that still go through review. One import per file, so retrying is harmless.

Uploads that were requested but never completed become 'expired' (object removed) through
the cleanup job.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE stored_files DROP CONSTRAINT stored_files_status_check;
        ALTER TABLE stored_files ADD CONSTRAINT stored_files_status_check
            CHECK (status IN ('pending','ready','rejected','expired'));

        CREATE TABLE catalogue_import_jobs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            file_id UUID NOT NULL UNIQUE REFERENCES stored_files(id) ON DELETE RESTRICT,
            kind TEXT NOT NULL DEFAULT 'products' CHECK (kind IN ('products')),
            status TEXT NOT NULL
                CHECK (status IN ('previewed','failed','published','cancelled','expired')),
            file_sha256 TEXT CHECK (file_sha256 IS NULL OR file_sha256 ~ '^[0-9a-f]{64}$'),
            importer_version TEXT NOT NULL,
            columns JSONB NOT NULL DEFAULT '[]'::jsonb,
            total_rows INTEGER NOT NULL DEFAULT 0 CHECK (total_rows >= 0),
            valid_rows INTEGER NOT NULL DEFAULT 0 CHECK (valid_rows >= 0),
            error_rows INTEGER NOT NULL DEFAULT 0 CHECK (error_rows >= 0),
            duplicate_rows INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_rows >= 0),
            created_rows INTEGER NOT NULL DEFAULT 0 CHECK (created_rows >= 0),
            error TEXT,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            published_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            published_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            CHECK (status <> 'published'
                   OR (published_at IS NOT NULL AND published_by IS NOT NULL)),
            CHECK (status <> 'failed' OR error IS NOT NULL)
        );
        CREATE INDEX ix_import_jobs_org_created
            ON catalogue_import_jobs(organization_id, created_at DESC);
        CREATE INDEX ix_import_jobs_previewed
            ON catalogue_import_jobs(created_at) WHERE status = 'previewed';

        CREATE TABLE catalogue_import_rows (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            job_id UUID NOT NULL REFERENCES catalogue_import_jobs(id) ON DELETE CASCADE,
            row_number INTEGER NOT NULL CHECK (row_number >= 2),
            status TEXT NOT NULL CHECK (status IN ('valid','error','duplicate','created')),
            raw JSONB NOT NULL,
            data JSONB,
            errors JSONB NOT NULL DEFAULT '[]'::jsonb,
            duplicate_of_product_id UUID REFERENCES products(id) ON DELETE RESTRICT,
            duplicate_of_row INTEGER,
            product_id UUID REFERENCES products(id) ON DELETE RESTRICT,
            UNIQUE (job_id, row_number),
            CHECK (status <> 'created' OR product_id IS NOT NULL)
        );
        CREATE INDEX ix_import_rows_job_status ON catalogue_import_rows(job_id, status, row_number);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE catalogue_import_rows;
        DROP TABLE catalogue_import_jobs;
        UPDATE stored_files SET status = 'rejected', rejection_reason = 'Upload expired'
            WHERE status = 'expired';
        ALTER TABLE stored_files DROP CONSTRAINT stored_files_status_check;
        ALTER TABLE stored_files ADD CONSTRAINT stored_files_status_check
            CHECK (status IN ('pending','ready','rejected'));
        """
    )
