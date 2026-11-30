"""Generated documents and company branding (Phase 6.3).

documents: one generated file (proposal PDF, BOM PDF or BOM Excel) made from a released BOM and
kept in the private files bucket. A row goes pending -> ready or failed once; after that the
database refuses any change, and documents are never deleted. Making a document again creates a
new row, so earlier files stay exactly as they were sent.

organization_branding gets a logo (an uploaded image) and stored_files a 'branding_logo' purpose.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-30
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE documents (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            project_revision_id UUID NOT NULL,
            bom_id UUID NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('proposal_pdf','bom_pdf','bom_xlsx')),
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','ready','failed')),
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            object_key TEXT UNIQUE,
            size_bytes BIGINT CHECK (size_bytes >= 0),
            sha256 TEXT,
            error TEXT,
            branding JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            completed_at TIMESTAMPTZ,
            FOREIGN KEY (project_revision_id, organization_id)
                REFERENCES project_revisions(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (bom_id, organization_id)
                REFERENCES bom_headers(id, organization_id) ON DELETE RESTRICT,
            CHECK (status <> 'ready'
                   OR (object_key IS NOT NULL AND size_bytes IS NOT NULL AND sha256 IS NOT NULL
                       AND completed_at IS NOT NULL))
        );
        CREATE INDEX ix_documents_bom ON documents(bom_id, created_at DESC);
        CREATE INDEX ix_documents_org ON documents(organization_id, created_at DESC);

        CREATE OR REPLACE FUNCTION guard_document() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'documents are never deleted (%)', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.status <> 'pending' THEN
                RAISE EXCEPTION '% document % is immutable', OLD.status, OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.id <> OLD.id OR NEW.organization_id <> OLD.organization_id
               OR NEW.bom_id <> OLD.bom_id OR NEW.kind <> OLD.kind THEN
                RAISE EXCEPTION 'document % cannot be moved', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER trg_document_guard BEFORE UPDATE OR DELETE ON documents
            FOR EACH ROW EXECUTE FUNCTION guard_document();

        ALTER TABLE organization_branding
            ADD COLUMN logo_file_id UUID REFERENCES stored_files(id) ON DELETE RESTRICT,
            ADD COLUMN updated_by UUID REFERENCES users(id) ON DELETE RESTRICT;

        ALTER TABLE stored_files DROP CONSTRAINT IF EXISTS stored_files_purpose_check;
        ALTER TABLE stored_files ADD CONSTRAINT stored_files_purpose_check
            CHECK (purpose IN ('datasheet','product_image','catalogue_import','branding_logo'));
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE stored_files DROP CONSTRAINT stored_files_purpose_check;
        ALTER TABLE stored_files ADD CONSTRAINT stored_files_purpose_check
            CHECK (purpose IN ('datasheet','product_image','catalogue_import'));
        ALTER TABLE organization_branding DROP COLUMN updated_by, DROP COLUMN logo_file_id;
        DROP TABLE documents;
        DROP FUNCTION guard_document();
        """
    )
