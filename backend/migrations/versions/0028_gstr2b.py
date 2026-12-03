"""GSTR-2B documents and IMS actions (Phase 9.4b).

gstr2b_documents: the inward documents in a GSTR-2B statement the company downloaded from the
    GST portal and imported, one row per supplier document. Each is matched to a supplier bill
    (same supplier GSTIN and invoice number) and carries the company's Invoice Management System
    action (pending, accepted, rejected), recorded here to be taken on the portal. Importing a
    period again updates the amounts and keeps the actions.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-03
"""

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE gstr2b_documents (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            period TEXT NOT NULL CHECK (period ~ '^[0-9]{6}$'),
            supplier_gstin TEXT NOT NULL
                CHECK (supplier_gstin ~ '^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$'),
            supplier_name TEXT CHECK (length(supplier_name) <= 200),
            doc_type TEXT NOT NULL CHECK (doc_type IN ('invoice','credit_note','debit_note')),
            doc_number TEXT NOT NULL CHECK (length(doc_number) BETWEEN 1 AND 40),
            doc_date DATE NOT NULL,
            taxable NUMERIC(18,2) NOT NULL,
            igst NUMERIC(18,2) NOT NULL DEFAULT 0,
            cgst NUMERIC(18,2) NOT NULL DEFAULT 0,
            sgst NUMERIC(18,2) NOT NULL DEFAULT 0,
            total NUMERIC(18,2) NOT NULL,
            itc_available BOOLEAN NOT NULL,
            reverse_charge BOOLEAN NOT NULL DEFAULT false,
            bill_id UUID,
            ims_action TEXT NOT NULL DEFAULT 'pending'
                CHECK (ims_action IN ('pending','accepted','rejected')),
            ims_reason TEXT CHECK (length(ims_reason) <= 300),
            imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (organization_id, period, supplier_gstin, doc_type, doc_number),
            FOREIGN KEY (bill_id, organization_id)
                REFERENCES supplier_bills(id, organization_id) ON DELETE SET NULL (bill_id)
        );
        CREATE INDEX ix_gstr2b_documents_period ON gstr2b_documents(organization_id, period);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE gstr2b_documents")
