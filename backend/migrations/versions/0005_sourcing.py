"""Sourcing: tenant-private suppliers and supplier offers.

Offers belong to one organization (prices are commercial data and never leak between tenants).
An offer's price fields never change: a new price is a new offer that replaces the old one,
so the chain of offers is the price history. Offers for the same supplier, product, region and
currency may not overlap in time (exclusion constraint).

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-27
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE EXTENSION IF NOT EXISTS btree_gist;

        -- Suppliers: NULL organization = platform supplier (read-only to tenants).
        ALTER TABLE suppliers
            ADD COLUMN normalized_name TEXT,
            ADD COLUMN website_url TEXT,
            ADD COLUMN contact_email TEXT,
            ADD COLUMN phone TEXT,
            ADD COLUMN gstin TEXT CHECK (gstin IS NULL OR gstin ~ '^[0-9A-Z]{15}$'),
            ADD COLUMN notes TEXT,
            ADD COLUMN created_by UUID REFERENCES users(id) ON DELETE RESTRICT;
        UPDATE suppliers SET normalized_name = lower(regexp_replace(name, '\\s+', ' ', 'g'));
        ALTER TABLE suppliers ALTER COLUMN normalized_name SET NOT NULL;
        CREATE UNIQUE INDEX uq_suppliers_global_name
            ON suppliers(normalized_name) WHERE organization_id IS NULL;
        CREATE UNIQUE INDEX uq_suppliers_tenant_name
            ON suppliers(organization_id, normalized_name) WHERE organization_id IS NOT NULL;

        -- Offers: owned by one organization; price fields are immutable (see trigger).
        ALTER TABLE supplier_offers
            ADD COLUMN organization_id UUID NOT NULL
                REFERENCES organizations(id) ON DELETE RESTRICT,
            ADD COLUMN supplier_sku TEXT,
            ADD COLUMN tax_included BOOLEAN NOT NULL DEFAULT false,
            ADD COLUMN notes TEXT,
            ADD COLUMN replaces_offer_id UUID REFERENCES supplier_offers(id) ON DELETE RESTRICT,
            ADD COLUMN created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD COLUMN updated_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD CONSTRAINT ck_offer_region CHECK (region_code ~ '^[A-Z]{2}(-[A-Z0-9]{1,3})?$'),
            ADD CONSTRAINT ck_offer_moq CHECK (moq IS NULL OR moq > 0),
            ADD CONSTRAINT ck_offer_lead_time
                CHECK (lead_time_days IS NULL OR lead_time_days <= 3650),
            ADD CONSTRAINT ck_offer_source CHECK (length(btrim(source)) > 0);
        UPDATE supplier_offers SET valid_from = created_at WHERE valid_from IS NULL;
        ALTER TABLE supplier_offers
            ALTER COLUMN valid_from SET NOT NULL,
            ALTER COLUMN valid_from SET DEFAULT now(),
            ADD CONSTRAINT ex_offer_no_overlap EXCLUDE USING gist (
                organization_id WITH =, supplier_id WITH =, product_id WITH =,
                region_code WITH =, currency_code WITH =,
                tstzrange(valid_from, valid_to) WITH &&
            );
        CREATE UNIQUE INDEX uq_offer_replaced_once
            ON supplier_offers(replaces_offer_id) WHERE replaces_offer_id IS NOT NULL;
        CREATE INDEX ix_offers_org_product ON supplier_offers(organization_id, product_id);
        CREATE INDEX ix_offers_org_created ON supplier_offers(organization_id, created_at DESC);

        CREATE FUNCTION guard_supplier_offer() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'supplier offers cannot be deleted; end their validity instead';
            END IF;
            IF NEW.organization_id IS DISTINCT FROM OLD.organization_id
               OR NEW.supplier_id IS DISTINCT FROM OLD.supplier_id
               OR NEW.product_id IS DISTINCT FROM OLD.product_id
               OR NEW.region_code IS DISTINCT FROM OLD.region_code
               OR NEW.currency_code IS DISTINCT FROM OLD.currency_code
               OR NEW.unit_price IS DISTINCT FROM OLD.unit_price
               OR NEW.tax_included IS DISTINCT FROM OLD.tax_included
               OR NEW.valid_from IS DISTINCT FROM OLD.valid_from
               OR NEW.source IS DISTINCT FROM OLD.source
               OR NEW.replaces_offer_id IS DISTINCT FROM OLD.replaces_offer_id THEN
                RAISE EXCEPTION 'offer price fields are immutable; create a replacement offer';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_supplier_offers_guard BEFORE UPDATE OR DELETE ON supplier_offers
            FOR EACH ROW EXECUTE FUNCTION guard_supplier_offer();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER trg_supplier_offers_guard ON supplier_offers;
        DROP FUNCTION guard_supplier_offer();
        DROP INDEX ix_offers_org_created;
        DROP INDEX ix_offers_org_product;
        DROP INDEX uq_offer_replaced_once;
        ALTER TABLE supplier_offers
            DROP CONSTRAINT ex_offer_no_overlap,
            ALTER COLUMN valid_from DROP DEFAULT,
            ALTER COLUMN valid_from DROP NOT NULL,
            DROP CONSTRAINT ck_offer_source, DROP CONSTRAINT ck_offer_lead_time,
            DROP CONSTRAINT ck_offer_moq, DROP CONSTRAINT ck_offer_region,
            DROP COLUMN updated_by, DROP COLUMN created_by, DROP COLUMN replaces_offer_id,
            DROP COLUMN notes, DROP COLUMN tax_included, DROP COLUMN supplier_sku,
            DROP COLUMN organization_id;
        DROP INDEX uq_suppliers_tenant_name;
        DROP INDEX uq_suppliers_global_name;
        ALTER TABLE suppliers
            DROP COLUMN created_by, DROP COLUMN notes, DROP COLUMN gstin, DROP COLUMN phone,
            DROP COLUMN contact_email, DROP COLUMN website_url, DROP COLUMN normalized_name;
        """
    )
