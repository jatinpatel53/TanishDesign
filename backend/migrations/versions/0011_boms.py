"""Bills of materials (Phase 6.1 and 6.2).

bom_headers, bom_lines and bom_price_snapshots come from the initial schema with their guards:
released BOMs and their lines cannot change (released -> superseded is the only move), and price
snapshots are append-only. This adds what a working BOM needs:

- header: a number per revision, currency and region for pricing, the string check it was built
  from, notes, optimistic locking, who made and released it, the BOM it replaces, and the totals
  frozen at release. At most one draft per revision.
- line: position, category, whether it was derived from the design or added by hand, the chosen
  price (a supplier offer, or a typed price with its reference), the tax rate and an exchange rate.
  Nothing is defaulted: a line without a price or tax rate blocks release.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-30
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

UNITS = "'nos','set','m','kg','lot'"


def upgrade() -> None:
    op.execute(
        f"""
        ALTER TABLE bom_headers
            ADD COLUMN bom_number INTEGER NOT NULL CHECK (bom_number > 0),
            ADD COLUMN currency_code currency_code NOT NULL,
            ADD COLUMN region_code TEXT,
            ADD COLUMN calculation_run_id UUID,
            ADD COLUMN notes TEXT,
            ADD COLUMN lock_version INTEGER NOT NULL DEFAULT 1,
            ADD COLUMN created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD COLUMN released_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD COLUMN supersedes_bom_id UUID REFERENCES bom_headers(id) ON DELETE RESTRICT,
            ADD COLUMN totals JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            ADD CONSTRAINT uq_bom_revision_number UNIQUE (project_revision_id, bom_number),
            ADD CONSTRAINT fk_bom_calc_run FOREIGN KEY (calculation_run_id, organization_id)
                REFERENCES calculation_runs(id, organization_id) ON DELETE RESTRICT;
        CREATE UNIQUE INDEX uq_bom_one_draft ON bom_headers(project_revision_id)
            WHERE status = 'draft';

        ALTER TABLE bom_lines
            ADD COLUMN position INTEGER NOT NULL CHECK (position > 0),
            ADD COLUMN category_code TEXT NOT NULL,
            ADD COLUMN origin TEXT NOT NULL CHECK (origin IN ('derived','manual')),
            ADD COLUMN price_source TEXT CHECK (price_source IN ('supplier_offer','manual')),
            ADD COLUMN supplier_offer_id UUID REFERENCES supplier_offers(id) ON DELETE RESTRICT,
            ADD COLUMN manual_unit_price NUMERIC(18,6) CHECK (manual_unit_price >= 0),
            ADD COLUMN manual_currency_code currency_code,
            ADD COLUMN manual_price_reference TEXT,
            ADD COLUMN tax_rate_percent NUMERIC(7,4)
                CHECK (tax_rate_percent >= 0 AND tax_rate_percent <= 100),
            ADD COLUMN fx_rate NUMERIC(18,8) CHECK (fx_rate > 0),
            ADD COLUMN fx_source TEXT,
            ADD COLUMN notes TEXT,
            ADD CONSTRAINT ck_bom_line_qty CHECK (quantity > 0),
            ADD CONSTRAINT ck_bom_line_unit CHECK (unit_code IN ({UNITS})),
            ADD CONSTRAINT ck_bom_line_offer
                CHECK (price_source IS DISTINCT FROM 'supplier_offer'
                       OR supplier_offer_id IS NOT NULL),
            ADD CONSTRAINT ck_bom_line_manual
                CHECK (price_source IS DISTINCT FROM 'manual'
                       OR (manual_unit_price IS NOT NULL AND manual_currency_code IS NOT NULL));
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE bom_lines
            DROP CONSTRAINT ck_bom_line_manual,
            DROP CONSTRAINT ck_bom_line_offer,
            DROP CONSTRAINT ck_bom_line_unit,
            DROP CONSTRAINT ck_bom_line_qty,
            DROP COLUMN notes, DROP COLUMN fx_source, DROP COLUMN fx_rate,
            DROP COLUMN tax_rate_percent, DROP COLUMN manual_price_reference,
            DROP COLUMN manual_currency_code, DROP COLUMN manual_unit_price,
            DROP COLUMN supplier_offer_id, DROP COLUMN price_source, DROP COLUMN origin,
            DROP COLUMN category_code, DROP COLUMN position;
        DROP INDEX uq_bom_one_draft;
        ALTER TABLE bom_headers
            DROP CONSTRAINT fk_bom_calc_run,
            DROP CONSTRAINT uq_bom_revision_number,
            DROP COLUMN updated_at, DROP COLUMN totals, DROP COLUMN supersedes_bom_id,
            DROP COLUMN released_by, DROP COLUMN created_by, DROP COLUMN lock_version,
            DROP COLUMN notes, DROP COLUMN calculation_run_id, DROP COLUMN region_code,
            DROP COLUMN currency_code, DROP COLUMN bom_number;
        """
    )
