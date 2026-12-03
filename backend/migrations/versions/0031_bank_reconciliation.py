"""Bank statement import and reconciliation (Phase 9.6b).

bank_statement_imports: one per uploaded statement file.
bank_statement_lines: each transaction on the bank's statement, signed (deposits positive,
    withdrawals negative). A line is matched to exactly one journal line on the same bank account
    for the same amount, or ignored; re-importing an overlapping statement skips lines already
    there (same date, amount, description, reference and running balance).

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-03
"""

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE bank_statement_imports (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            account_id UUID NOT NULL,
            filename TEXT CHECK (length(filename) <= 200),
            added INTEGER NOT NULL,
            skipped INTEGER NOT NULL,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT
        );

        CREATE TABLE bank_statement_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            account_id UUID NOT NULL,
            import_id UUID NOT NULL,
            txn_date DATE NOT NULL,
            description TEXT NOT NULL CHECK (length(description) <= 500),
            reference TEXT CHECK (length(reference) <= 100),
            amount NUMERIC(18,2) NOT NULL CHECK (amount <> 0),
            balance NUMERIC(18,2),
            fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64),
            status TEXT NOT NULL DEFAULT 'unmatched'
                CHECK (status IN ('unmatched','matched','ignored')),
            journal_line_id UUID UNIQUE REFERENCES journal_lines(id) ON DELETE RESTRICT,
            matched_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            matched_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (organization_id, account_id, fingerprint),
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (import_id, organization_id)
                REFERENCES bank_statement_imports(id, organization_id) ON DELETE CASCADE,
            CHECK ((status = 'matched') = (journal_line_id IS NOT NULL))
        );
        CREATE INDEX ix_bank_lines_account
            ON bank_statement_lines(organization_id, account_id, txn_date);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE bank_statement_lines;
        DROP TABLE bank_statement_imports;
        """
    )
