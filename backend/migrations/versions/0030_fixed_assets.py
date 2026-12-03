"""Fixed assets and depreciation (Phase 9.6a).

fixed_assets: the register. Buying the asset is posted as usual (supplier bill, expense or
    journal to a fixed-asset account); the register records its cost, the date it was put to use
    and how it is depreciated: straight line (SLM) or written-down value (WDV) at a yearly rate,
    as in the Companies Act and Income-tax Act schedules. Disposal posts the sale and the gain or
    loss and closes the asset.
depreciation_runs: one per company and date; depreciation is charged for every active asset up
    to that date, by days, in one journal entry. depreciation_lines splits it by asset. The latest
    run can be undone (reversal entry), which puts each asset back where it was.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-03
"""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE fixed_assets (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            code TEXT NOT NULL CHECK (code ~ '^[A-Za-z0-9/_-]{1,30}$'),
            name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
            account_id UUID NOT NULL,
            put_to_use DATE NOT NULL,
            cost NUMERIC(18,2) NOT NULL CHECK (cost > 0),
            salvage NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (salvage >= 0),
            method TEXT NOT NULL CHECK (method IN ('slm','wdv')),
            rate NUMERIC(6,2) NOT NULL CHECK (rate > 0 AND rate <= 100),
            opening_depreciation NUMERIC(18,2) NOT NULL DEFAULT 0
                CHECK (opening_depreciation >= 0),
            depreciated NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (depreciated >= 0),
            depreciated_through DATE,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disposed')),
            disposed_on DATE,
            disposal_amount NUMERIC(18,2) CHECK (disposal_amount >= 0),
            disposal_journal_id UUID,
            notes TEXT CHECK (length(notes) <= 1000),
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            UNIQUE (organization_id, code),
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (disposal_journal_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            CHECK (salvage < cost),
            CHECK (opening_depreciation + depreciated <= cost - salvage),
            CHECK ((status = 'disposed') = (disposed_on IS NOT NULL)),
            CHECK ((status = 'disposed') = (disposal_journal_id IS NOT NULL)),
            CHECK ((status = 'disposed') = (disposal_amount IS NOT NULL))
        );

        CREATE TABLE depreciation_runs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            through DATE NOT NULL,
            amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
            journal_entry_id UUID NOT NULL,
            reversal_journal_id UUID,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            FOREIGN KEY (journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (reversal_journal_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT
        );
        CREATE INDEX ix_depreciation_runs_org ON depreciation_runs(organization_id, through DESC);

        CREATE TABLE depreciation_lines (
            run_id UUID NOT NULL,
            organization_id UUID NOT NULL,
            asset_id UUID NOT NULL,
            date_from DATE NOT NULL,
            date_to DATE NOT NULL,
            prev_through DATE,
            amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
            PRIMARY KEY (run_id, asset_id),
            FOREIGN KEY (run_id, organization_id)
                REFERENCES depreciation_runs(id, organization_id) ON DELETE CASCADE,
            FOREIGN KEY (asset_id, organization_id)
                REFERENCES fixed_assets(id, organization_id) ON DELETE CASCADE,
            CHECK (date_to >= date_from)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE depreciation_lines;
        DROP TABLE depreciation_runs;
        DROP TABLE fixed_assets;
        """
    )
