"""Foreign-currency export invoices and receipts (Phase 9.6d).

The books stay in rupees. An export invoice (place of supply 97, other territory) can be
raised in a foreign currency at an exchange rate: its lines keep the foreign price and every
amount is also held in rupees at that rate. A receipt in that currency is converted at the
rate on the day it is received; the difference from the invoice's rate is posted as an
exchange gain or loss.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-03
"""

from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE sales_invoices
            ADD COLUMN currency_code CHAR(3) NOT NULL DEFAULT 'INR'
                CHECK (currency_code ~ '^[A-Z]{3}$'),
            ADD COLUMN exchange_rate NUMERIC(14,6) CHECK (exchange_rate > 0),
            ADD COLUMN foreign_total NUMERIC(18,2) CHECK (foreign_total >= 0),
            ADD COLUMN export_lut TEXT CHECK (length(export_lut) <= 40),
            ADD CONSTRAINT sales_invoices_currency_rate
                CHECK ((currency_code = 'INR') = (exchange_rate IS NULL)),
            ADD CONSTRAINT sales_invoices_currency_total
                CHECK ((currency_code = 'INR') = (foreign_total IS NULL)),
            ADD CONSTRAINT sales_invoices_currency_export
                CHECK (currency_code = 'INR' OR place_of_supply = '97');
        ALTER TABLE sales_invoice_lines
            ADD COLUMN foreign_unit_price NUMERIC(18,2) CHECK (foreign_unit_price >= 0);
        ALTER TABLE settlements
            ADD COLUMN currency_code CHAR(3) NOT NULL DEFAULT 'INR'
                CHECK (currency_code ~ '^[A-Z]{3}$'),
            ADD COLUMN foreign_amount NUMERIC(18,2) CHECK (foreign_amount > 0),
            ADD COLUMN exchange_rate NUMERIC(14,6) CHECK (exchange_rate > 0),
            ADD COLUMN fx_difference NUMERIC(18,2) NOT NULL DEFAULT 0,
            ADD CONSTRAINT settlements_currency
                CHECK ((currency_code = 'INR') = (foreign_amount IS NULL)
                       AND (currency_code = 'INR') = (exchange_rate IS NULL)),
            ADD CONSTRAINT settlements_fx_only_foreign
                CHECK (currency_code <> 'INR' OR fx_difference = 0);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE settlements
            DROP CONSTRAINT settlements_fx_only_foreign,
            DROP CONSTRAINT settlements_currency,
            DROP COLUMN fx_difference, DROP COLUMN exchange_rate,
            DROP COLUMN foreign_amount, DROP COLUMN currency_code;
        ALTER TABLE sales_invoice_lines DROP COLUMN foreign_unit_price;
        ALTER TABLE sales_invoices
            DROP CONSTRAINT sales_invoices_currency_export,
            DROP CONSTRAINT sales_invoices_currency_total,
            DROP CONSTRAINT sales_invoices_currency_rate,
            DROP COLUMN export_lut, DROP COLUMN foreign_total,
            DROP COLUMN exchange_rate, DROP COLUMN currency_code;
        """
    )
