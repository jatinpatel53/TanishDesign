"""Customers and contacts (Phase 3.1).

Extends the customers table from the initial schema with the fields a solar EPC needs for
quotes and invoices (type, GSTIN, billing address, notes, archive status) and adds
customer_contacts. Customers are always private to one organization; contacts carry the
organization id too, so the composite foreign key keeps them inside the same tenant.
At most one primary contact per customer (partial unique index).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE customers
            ADD COLUMN customer_type TEXT NOT NULL DEFAULT 'residential'
                CHECK (customer_type IN
                    ('residential','commercial','industrial','institutional','government')),
            ADD COLUMN gstin TEXT CHECK (gstin IS NULL OR gstin ~ '^[0-9A-Z]{15}$'),
            ADD COLUMN address_line1 TEXT,
            ADD COLUMN address_line2 TEXT,
            ADD COLUMN city TEXT,
            ADD COLUMN region TEXT,
            ADD COLUMN postal_code TEXT,
            ADD COLUMN country_code country_code NOT NULL DEFAULT 'IN',
            ADD COLUMN notes TEXT,
            ADD COLUMN status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active','archived')),
            ADD COLUMN created_by UUID REFERENCES users(id) ON DELETE RESTRICT;
        CREATE INDEX ix_customers_org_name ON customers(organization_id, lower(name), id);

        CREATE TABLE customer_contacts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL,
            customer_id UUID NOT NULL,
            name TEXT NOT NULL CHECK (length(btrim(name)) > 0),
            designation TEXT,
            email CITEXT,
            phone TEXT,
            is_primary BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            FOREIGN KEY (customer_id, organization_id)
                REFERENCES customers(id, organization_id) ON DELETE CASCADE
        );
        CREATE INDEX ix_customer_contacts_customer ON customer_contacts(customer_id);
        CREATE UNIQUE INDEX uq_customer_contacts_primary
            ON customer_contacts(customer_id) WHERE is_primary;
        CREATE TRIGGER trg_customer_contacts_updated_at BEFORE UPDATE ON customer_contacts
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE customer_contacts;
        DROP INDEX ix_customers_org_name;
        ALTER TABLE customers
            DROP COLUMN created_by, DROP COLUMN status, DROP COLUMN notes,
            DROP COLUMN country_code, DROP COLUMN postal_code, DROP COLUMN region,
            DROP COLUMN city, DROP COLUMN address_line2, DROP COLUMN address_line1,
            DROP COLUMN gstin, DROP COLUMN customer_type;
        """
    )
