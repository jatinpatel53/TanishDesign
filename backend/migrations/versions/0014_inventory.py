"""Inventory: warehouses, stock items, append-only stock movements, balances (Phase 7.4).

warehouses: a company's stores. Deactivated, never deleted.
inventory_items: what the company stocks, with a unit. Usually linked to a catalogue product the
    company can see; an item may also be unlinked (sundries). One item per product per company.
stock_movements: the ledger. Append-only: rows are never changed or deleted, and a mistake is
    corrected with a reversal that points at the movement it undoes (at most one reversal each).
    A transfer is two movements that share a transfer_id. An optional idempotency key per company
    stops a double-click or retry from posting the same movement twice.
stock_balances: on-hand quantity per warehouse and item. Only the movement trigger writes it, in
    the same transaction as the movement, with the balance row locked; it can never go below zero,
    so a movement that would make stock negative is rejected as a whole. balance_after on each
    movement records the running balance.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-30
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

UNITS = "'nos','set','m','kg','lot'"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE warehouses (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id),
            code TEXT NOT NULL CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{{0,19}}$'),
            name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
            city TEXT,
            state TEXT,
            is_active BOOLEAN NOT NULL DEFAULT true,
            created_by UUID REFERENCES users(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (organization_id, code),
            UNIQUE (organization_id, id)
        );

        CREATE TABLE inventory_items (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id),
            product_id UUID REFERENCES products(id),
            sku TEXT NOT NULL CHECK (length(sku) BETWEEN 1 AND 60),
            name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
            unit_code TEXT NOT NULL CHECK (unit_code IN ({UNITS})),
            reorder_level NUMERIC(14,3) CHECK (reorder_level >= 0),
            is_active BOOLEAN NOT NULL DEFAULT true,
            created_by UUID REFERENCES users(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (organization_id, sku),
            UNIQUE (organization_id, id)
        );
        CREATE UNIQUE INDEX uq_inventory_items_product
            ON inventory_items(organization_id, product_id) WHERE product_id IS NOT NULL;

        CREATE TABLE stock_balances (
            organization_id UUID NOT NULL,
            warehouse_id UUID NOT NULL,
            item_id UUID NOT NULL,
            on_hand NUMERIC(14,3) NOT NULL DEFAULT 0
                CONSTRAINT ck_stock_not_negative CHECK (on_hand >= 0),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (warehouse_id, item_id),
            FOREIGN KEY (organization_id, warehouse_id) REFERENCES warehouses(organization_id, id),
            FOREIGN KEY (organization_id, item_id) REFERENCES inventory_items(organization_id, id)
        );
        CREATE INDEX ix_stock_balances_item ON stock_balances(organization_id, item_id);

        CREATE TABLE stock_movements (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL,
            warehouse_id UUID NOT NULL,
            item_id UUID NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN
                ('receipt','issue','adjustment','transfer_out','transfer_in','reversal')),
            quantity NUMERIC(14,3) NOT NULL CHECK (quantity <> 0),
            balance_after NUMERIC(14,3) NOT NULL,
            unit_cost NUMERIC(18,6) CHECK (unit_cost >= 0),
            currency_code CHAR(3) CHECK (currency_code ~ '^[A-Z]{{3}}$'),
            reference TEXT CHECK (length(reference) <= 120),
            note TEXT CHECK (length(note) <= 500),
            transfer_id UUID,
            reverses_id UUID UNIQUE REFERENCES stock_movements(id),
            idempotency_key TEXT CHECK (length(idempotency_key) BETWEEN 8 AND 80),
            created_by UUID NOT NULL REFERENCES users(id),
            created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (organization_id, warehouse_id) REFERENCES warehouses(organization_id, id),
            FOREIGN KEY (organization_id, item_id) REFERENCES inventory_items(organization_id, id),
            UNIQUE (organization_id, idempotency_key),
            CHECK ((unit_cost IS NULL) = (currency_code IS NULL)),
            CHECK (kind NOT IN ('receipt','transfer_in') OR quantity > 0),
            CHECK (kind NOT IN ('issue','transfer_out') OR quantity < 0),
            CHECK ((kind IN ('transfer_in','transfer_out')) = (transfer_id IS NOT NULL)),
            CHECK ((kind = 'reversal') = (reverses_id IS NOT NULL)),
            CHECK (kind NOT IN ('adjustment','reversal') OR note IS NOT NULL)
        );
        CREATE INDEX ix_stock_movements_item
            ON stock_movements(organization_id, item_id, created_at DESC, id DESC);
        CREATE INDEX ix_stock_movements_org
            ON stock_movements(organization_id, created_at DESC, id DESC);

        -- Balances are written only from inside the movement trigger.
        CREATE OR REPLACE FUNCTION guard_stock_balance() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF pg_trigger_depth() < 2 THEN
                RAISE EXCEPTION 'stock balances change only by posting a stock movement'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END;
        $$;
        CREATE TRIGGER trg_stock_balance_guard BEFORE INSERT OR UPDATE OR DELETE
            ON stock_balances FOR EACH ROW EXECUTE FUNCTION guard_stock_balance();

        CREATE OR REPLACE FUNCTION post_stock_movement() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            orig stock_movements%ROWTYPE;
            current_qty NUMERIC(14,3);
        BEGIN
            IF NEW.kind = 'reversal' THEN
                SELECT * INTO orig FROM stock_movements WHERE id = NEW.reverses_id;
                IF orig.kind = 'reversal' THEN
                    RAISE EXCEPTION 'a reversal cannot itself be reversed'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF orig.organization_id <> NEW.organization_id
                   OR orig.warehouse_id <> NEW.warehouse_id
                   OR orig.item_id <> NEW.item_id
                   OR NEW.quantity <> -orig.quantity THEN
                    RAISE EXCEPTION 'a reversal must exactly undo its movement'
                        USING ERRCODE = 'check_violation';
                END IF;
            END IF;
            INSERT INTO stock_balances (organization_id, warehouse_id, item_id, on_hand)
                VALUES (NEW.organization_id, NEW.warehouse_id, NEW.item_id, 0)
                ON CONFLICT (warehouse_id, item_id) DO NOTHING;
            SELECT on_hand INTO current_qty FROM stock_balances
                WHERE warehouse_id = NEW.warehouse_id AND item_id = NEW.item_id FOR UPDATE;
            IF current_qty + NEW.quantity < 0 THEN
                RAISE EXCEPTION 'not enough stock: % on hand, % requested',
                    current_qty, -NEW.quantity
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_stock_not_negative';
            END IF;
            UPDATE stock_balances
                SET on_hand = current_qty + NEW.quantity, updated_at = now()
                WHERE warehouse_id = NEW.warehouse_id AND item_id = NEW.item_id;
            NEW.balance_after := current_qty + NEW.quantity;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER trg_stock_movement_post BEFORE INSERT ON stock_movements
            FOR EACH ROW EXECUTE FUNCTION post_stock_movement();
        CREATE TRIGGER trg_stock_movement_append_only BEFORE UPDATE OR DELETE ON stock_movements
            FOR EACH ROW EXECUTE FUNCTION reject_modification();

        CREATE TRIGGER trg_warehouses_updated BEFORE UPDATE ON warehouses
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_inventory_items_updated BEFORE UPDATE ON inventory_items
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_warehouses_no_delete BEFORE DELETE ON warehouses
            FOR EACH ROW EXECUTE FUNCTION reject_modification();
        CREATE TRIGGER trg_inventory_items_no_delete BEFORE DELETE ON inventory_items
            FOR EACH ROW EXECUTE FUNCTION reject_modification();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE stock_movements;
        DROP TABLE stock_balances;
        DROP TABLE inventory_items;
        DROP TABLE warehouses;
        DROP FUNCTION post_stock_movement();
        DROP FUNCTION guard_stock_balance();
        """
    )
