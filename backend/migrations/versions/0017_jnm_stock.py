"""JNM stock shared with chosen companies (open decision 10).

jnm_stock_settings: one row naming the company whose stock is "JNM stock" (JNM's own company on
    the platform). Set by a platform admin.
jnm_stock_access: which companies may see JNM stock and price BOM lines from it. A platform admin
    grants or revokes access per company; at most one open grant per company. A grant is never
    deleted: revoking stamps who and when, so the history stays.
inventory_items.shared / partner_price: on the source company's stock items, which items are
    shown to granted companies and at what price (INR, before tax). Only items linked to a
    catalogue product can be shared, so BOM lines can match them.
bom_lines.jnm_item_id: a BOM line priced from JNM stock (price_source 'jnm_inventory'). The
    price is read live while the BOM is a draft and frozen in the price snapshot at release.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-01
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE jnm_stock_settings (
            id BOOLEAN PRIMARY KEY DEFAULT true CHECK (id),
            source_organization_id UUID REFERENCES organizations(id) ON DELETE RESTRICT,
            updated_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        INSERT INTO jnm_stock_settings (id) VALUES (true);
        CREATE TRIGGER trg_jnm_stock_settings_updated BEFORE UPDATE ON jnm_stock_settings
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE jnm_stock_access (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            note TEXT CHECK (length(note) <= 500),
            granted_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            revoked_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            revoked_at TIMESTAMPTZ,
            CONSTRAINT ck_jnm_access_revoked CHECK ((revoked_by IS NULL) = (revoked_at IS NULL))
        );
        CREATE UNIQUE INDEX uq_jnm_access_open ON jnm_stock_access(organization_id)
            WHERE revoked_at IS NULL;

        CREATE OR REPLACE FUNCTION guard_jnm_access() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'JNM stock grants are never deleted; revoke instead'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_jnm_access_kept';
            END IF;
            IF OLD.revoked_at IS NOT NULL
               OR NEW.organization_id <> OLD.organization_id
               OR NEW.granted_by <> OLD.granted_by
               OR NEW.granted_at <> OLD.granted_at
               OR NEW.note IS DISTINCT FROM OLD.note THEN
                RAISE EXCEPTION 'a JNM stock grant can only be revoked, once'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_jnm_access_kept';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_jnm_access BEFORE UPDATE OR DELETE ON jnm_stock_access
            FOR EACH ROW EXECUTE FUNCTION guard_jnm_access();

        ALTER TABLE inventory_items
            ADD COLUMN shared BOOLEAN NOT NULL DEFAULT false,
            ADD COLUMN partner_price NUMERIC(18,6) CHECK (partner_price >= 0),
            ADD CONSTRAINT ck_inventory_shared_product
                CHECK (NOT shared OR product_id IS NOT NULL);
        CREATE INDEX ix_inventory_items_shared ON inventory_items(organization_id, product_id)
            WHERE shared;

        ALTER TABLE bom_lines
            DROP CONSTRAINT bom_lines_price_source_check,
            ADD CONSTRAINT bom_lines_price_source_check
                CHECK (price_source IN ('supplier_offer','manual','jnm_inventory')),
            ADD COLUMN jnm_item_id UUID REFERENCES inventory_items(id) ON DELETE RESTRICT,
            ADD CONSTRAINT ck_bom_line_jnm
                CHECK (price_source IS DISTINCT FROM 'jnm_inventory' OR jnm_item_id IS NOT NULL);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE bom_lines SET price_source = NULL WHERE price_source = 'jnm_inventory'
            AND bom_id IN (SELECT id FROM bom_headers WHERE status = 'draft');
        ALTER TABLE bom_lines
            DROP CONSTRAINT ck_bom_line_jnm,
            DROP COLUMN jnm_item_id,
            DROP CONSTRAINT bom_lines_price_source_check,
            ADD CONSTRAINT bom_lines_price_source_check
                CHECK (price_source IN ('supplier_offer','manual'));
        DROP INDEX ix_inventory_items_shared;
        ALTER TABLE inventory_items
            DROP CONSTRAINT ck_inventory_shared_product,
            DROP COLUMN partner_price,
            DROP COLUMN shared;
        DROP TABLE jnm_stock_access;
        DROP FUNCTION guard_jnm_access();
        DROP TABLE jnm_stock_settings;
        """
    )
