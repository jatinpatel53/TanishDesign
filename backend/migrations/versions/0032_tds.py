"""TDS deducted from suppliers and suffered on sales (Phase 9.6c).

tds_entries: each deduction. 'deducted': tax the company withholds from a supplier's bill,
    posted as a settlement of the bill into TDS payable. 'suffered': tax a customer withheld
    from an invoice, posted as a settlement of the invoice into TDS receivable. Section, rate,
    base and the party's PAN are kept as used, so a later rate change never rewrites history.
tds_challans: a deposit of one month's deductions to the government (bank challan), with
    interest for late deposit; every deduction it covers points at it.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-03
"""

from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE tds_challans (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            period CHAR(7) NOT NULL CHECK (period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
            paid_on DATE NOT NULL,
            amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
            interest NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (interest >= 0),
            challan_number TEXT NOT NULL CHECK (challan_number ~ '^[0-9]{1,10}$'),
            bsr_code TEXT NOT NULL CHECK (bsr_code ~ '^[0-9]{7}$'),
            journal_entry_id UUID NOT NULL,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            FOREIGN KEY (journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT
        );

        CREATE TABLE tds_entries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            direction TEXT NOT NULL CHECK (direction IN ('deducted','suffered')),
            status TEXT NOT NULL DEFAULT 'posted' CHECK (status IN ('posted','cancelled')),
            settlement_id UUID NOT NULL UNIQUE REFERENCES settlements(id) ON DELETE RESTRICT,
            section TEXT NOT NULL CHECK (section ~ '^[a-z_]{2,30}$'),
            act_reference TEXT NOT NULL CHECK (length(act_reference) <= 60),
            payment_code TEXT CHECK (payment_code ~ '^[0-9]{4}$'),
            party_name TEXT NOT NULL CHECK (length(party_name) BETWEEN 1 AND 200),
            pan TEXT CHECK (pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
            entry_date DATE NOT NULL,
            base_amount NUMERIC(18,2) NOT NULL CHECK (base_amount > 0),
            rate NUMERIC(6,3) NOT NULL CHECK (rate > 0 AND rate <= 50),
            amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
            certificate TEXT CHECK (length(certificate) <= 40),
            challan_id UUID,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            FOREIGN KEY (challan_id, organization_id)
                REFERENCES tds_challans(id, organization_id) ON DELETE RESTRICT,
            CHECK (direction = 'deducted' OR challan_id IS NULL)
        );
        CREATE INDEX ix_tds_entries_org_date ON tds_entries(organization_id, entry_date);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE tds_entries;
        DROP TABLE tds_challans;
        """
    )
