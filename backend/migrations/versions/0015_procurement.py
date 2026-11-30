"""Procurement: purchase requests, supplier quotes, purchase orders, receipts (Phase 7.5).

purchase_requests: what the company needs to buy. draft -> submitted -> approved | rejected;
    approved -> ordered once a purchase order is raised from it; cancelled from any open state.
    Lines change only while the request is a draft. Numbered PR-n per company.
quote_requests / quote_lines: one per supplier for a request. A supplier's answer is recorded as
    prices per request line (lines it did not quote are simply missing). Prices are supplier
    quotes, never stock, and never change a catalogue offer.
purchase_orders / purchase_order_lines: what was ordered from one supplier, numbered PO-n.
    draft -> issued -> partially_received -> received; an issued order with nothing received can be
    cancelled, a partly received one can be closed short. Lines change only while the order is a
    draft. received_quantity is written only by the database when a stock receipt that points at
    the line is posted (or reversed), so it always equals the ledger and never exceeds the order.

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-30
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE purchase_requests (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id),
            number INTEGER NOT NULL CHECK (number > 0),
            title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 160),
            status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN
                ('draft','submitted','approved','rejected','ordered','cancelled')),
            needed_by DATE,
            project_id UUID REFERENCES projects(id),
            notes TEXT CHECK (length(notes) <= 2000),
            requested_by UUID NOT NULL REFERENCES users(id),
            submitted_at TIMESTAMPTZ,
            decided_by UUID REFERENCES users(id),
            decided_at TIMESTAMPTZ,
            decision_note TEXT CHECK (length(decision_note) <= 500),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (organization_id, number),
            UNIQUE (organization_id, id),
            CHECK (status <> 'rejected' OR decision_note IS NOT NULL),
            CHECK ((status IN ('approved','rejected','ordered')) <= (decided_at IS NOT NULL))
        );
        CREATE INDEX ix_purchase_requests_org
            ON purchase_requests(organization_id, number DESC);

        CREATE TABLE purchase_request_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL,
            request_id UUID NOT NULL,
            item_id UUID NOT NULL,
            quantity NUMERIC(14,3) NOT NULL CHECK (quantity > 0),
            note TEXT CHECK (length(note) <= 300),
            FOREIGN KEY (organization_id, request_id)
                REFERENCES purchase_requests(organization_id, id) ON DELETE CASCADE,
            FOREIGN KEY (organization_id, item_id) REFERENCES inventory_items(organization_id, id),
            UNIQUE (request_id, item_id),
            UNIQUE (request_id, id)
        );

        CREATE TABLE quote_requests (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL,
            request_id UUID NOT NULL,
            supplier_id UUID NOT NULL REFERENCES suppliers(id),
            status TEXT NOT NULL DEFAULT 'requested'
                CHECK (status IN ('requested','received','declined')),
            currency_code CHAR(3) CHECK (currency_code ~ '^[A-Z]{3}$'),
            valid_until DATE,
            supplier_reference TEXT CHECK (length(supplier_reference) <= 120),
            notes TEXT CHECK (length(notes) <= 1000),
            created_by UUID NOT NULL REFERENCES users(id),
            responded_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            FOREIGN KEY (organization_id, request_id)
                REFERENCES purchase_requests(organization_id, id),
            UNIQUE (request_id, supplier_id),
            UNIQUE (organization_id, id),
            CHECK ((status = 'received') = (currency_code IS NOT NULL AND responded_at IS NOT NULL)
                   OR status = 'declined')
        );

        CREATE TABLE quote_lines (
            quote_id UUID NOT NULL REFERENCES quote_requests(id) ON DELETE CASCADE,
            request_line_id UUID NOT NULL REFERENCES purchase_request_lines(id),
            unit_price NUMERIC(18,6) NOT NULL CHECK (unit_price >= 0),
            lead_time_days INTEGER CHECK (lead_time_days BETWEEN 0 AND 365),
            note TEXT CHECK (length(note) <= 300),
            PRIMARY KEY (quote_id, request_line_id)
        );

        CREATE TABLE purchase_orders (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id),
            number INTEGER NOT NULL CHECK (number > 0),
            supplier_id UUID NOT NULL REFERENCES suppliers(id),
            warehouse_id UUID NOT NULL,
            request_id UUID,
            quote_id UUID,
            status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN
                ('draft','issued','partially_received','received','closed','cancelled')),
            currency_code CHAR(3) NOT NULL CHECK (currency_code ~ '^[A-Z]{3}$'),
            expected_date DATE,
            notes TEXT CHECK (length(notes) <= 2000),
            idempotency_key TEXT CHECK (length(idempotency_key) BETWEEN 8 AND 80),
            created_by UUID NOT NULL REFERENCES users(id),
            issued_at TIMESTAMPTZ,
            closed_at TIMESTAMPTZ,
            close_note TEXT CHECK (length(close_note) <= 500),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            FOREIGN KEY (organization_id, warehouse_id) REFERENCES warehouses(organization_id, id),
            FOREIGN KEY (organization_id, request_id)
                REFERENCES purchase_requests(organization_id, id),
            FOREIGN KEY (organization_id, quote_id) REFERENCES quote_requests(organization_id, id),
            UNIQUE (organization_id, number),
            UNIQUE (organization_id, id),
            UNIQUE (organization_id, idempotency_key),
            UNIQUE (quote_id),
            CHECK ((status = 'draft') = (issued_at IS NULL)
                   OR (status = 'cancelled' AND issued_at IS NULL)),
            CHECK ((status IN ('closed','cancelled')) = (closed_at IS NOT NULL))
        );
        CREATE INDEX ix_purchase_orders_org ON purchase_orders(organization_id, number DESC);

        CREATE TABLE purchase_order_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL,
            order_id UUID NOT NULL,
            item_id UUID NOT NULL,
            quantity NUMERIC(14,3) NOT NULL CHECK (quantity > 0),
            unit_price NUMERIC(18,6) NOT NULL CHECK (unit_price >= 0),
            received_quantity NUMERIC(14,3) NOT NULL DEFAULT 0,
            request_line_id UUID REFERENCES purchase_request_lines(id),
            FOREIGN KEY (organization_id, order_id)
                REFERENCES purchase_orders(organization_id, id) ON DELETE CASCADE,
            FOREIGN KEY (organization_id, item_id) REFERENCES inventory_items(organization_id, id),
            UNIQUE (order_id, item_id),
            CONSTRAINT ck_po_line_received_within_order
                CHECK (received_quantity >= 0 AND received_quantity <= quantity)
        );

        ALTER TABLE stock_movements
            ADD COLUMN purchase_order_line_id UUID REFERENCES purchase_order_lines(id);
        CREATE INDEX ix_stock_movements_po_line ON stock_movements(purchase_order_line_id)
            WHERE purchase_order_line_id IS NOT NULL;

        -- Lines change only while their request or order is a draft.
        CREATE OR REPLACE FUNCTION guard_draft_lines() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            parent_status TEXT;
            r RECORD;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                r := OLD;
            ELSE
                r := NEW;
            END IF;
            IF TG_TABLE_NAME = 'purchase_request_lines' THEN
                SELECT status INTO parent_status FROM purchase_requests WHERE id = r.request_id;
            ELSE
                -- The receipt trigger keeps received_quantity in step with the stock ledger.
                IF TG_OP = 'UPDATE' AND pg_trigger_depth() > 1
                   AND (NEW.quantity, NEW.unit_price, NEW.item_id)
                       IS NOT DISTINCT FROM (OLD.quantity, OLD.unit_price, OLD.item_id) THEN
                    RETURN NEW;
                END IF;
                IF TG_OP = 'UPDATE' AND NEW.received_quantity <> OLD.received_quantity THEN
                    RAISE EXCEPTION 'received quantity changes only by posting a stock receipt'
                        USING ERRCODE = 'restrict_violation';
                END IF;
                SELECT status INTO parent_status FROM purchase_orders WHERE id = r.order_id;
            END IF;
            -- A parent being deleted (cascade) has already gone; allow its lines to follow.
            IF parent_status IS NOT NULL AND parent_status <> 'draft' THEN
                RAISE EXCEPTION 'lines can only change while the % is a draft',
                    CASE WHEN TG_TABLE_NAME = 'purchase_request_lines'
                         THEN 'purchase request' ELSE 'purchase order' END
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN r;
        END;
        $$;
        CREATE TRIGGER trg_pr_lines_draft BEFORE INSERT OR UPDATE OR DELETE
            ON purchase_request_lines FOR EACH ROW EXECUTE FUNCTION guard_draft_lines();
        CREATE TRIGGER trg_po_lines_draft BEFORE INSERT OR UPDATE OR DELETE
            ON purchase_order_lines FOR EACH ROW EXECUTE FUNCTION guard_draft_lines();

        -- Allowed status changes, so no code path can skip a step.
        CREATE OR REPLACE FUNCTION guard_procurement_status() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            ok BOOLEAN;
        BEGIN
            IF NEW.status = OLD.status THEN
                RETURN NEW;
            END IF;
            IF TG_TABLE_NAME = 'purchase_requests' THEN
                ok := (OLD.status, NEW.status) IN (
                    ('draft','submitted'), ('draft','cancelled'),
                    ('submitted','approved'), ('submitted','rejected'),
                    ('submitted','cancelled'),
                    ('approved','ordered'), ('approved','cancelled'));
            ELSE
                ok := (OLD.status, NEW.status) IN (
                    ('draft','issued'), ('draft','cancelled'),
                    ('issued','cancelled'), ('partially_received','closed'))
                    OR (pg_trigger_depth() > 1
                        AND OLD.status IN ('issued','partially_received','received')
                        AND NEW.status IN ('issued','partially_received','received'));
                IF NEW.status = 'cancelled' AND EXISTS (
                    SELECT 1 FROM purchase_order_lines
                    WHERE order_id = NEW.id AND received_quantity > 0) THEN
                    ok := false;
                END IF;
            END IF;
            IF NOT ok THEN
                RAISE EXCEPTION 'cannot move from % to %', OLD.status, NEW.status
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'ck_procurement_status_flow';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER trg_purchase_requests_status BEFORE UPDATE ON purchase_requests
            FOR EACH ROW EXECUTE FUNCTION guard_procurement_status();
        CREATE TRIGGER trg_purchase_orders_status BEFORE UPDATE ON purchase_orders
            FOR EACH ROW EXECUTE FUNCTION guard_procurement_status();

        -- A quote line must price a line of the same request.
        CREATE OR REPLACE FUNCTION check_quote_line() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM quote_requests q
                JOIN purchase_request_lines l ON l.request_id = q.request_id
                WHERE q.id = NEW.quote_id AND l.id = NEW.request_line_id) THEN
                RAISE EXCEPTION 'a quote line must price a line of its own request'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER trg_quote_lines_check BEFORE INSERT OR UPDATE ON quote_lines
            FOR EACH ROW EXECUTE FUNCTION check_quote_line();

        -- Receipts against an order: the reversal of one carries the same line; check the item.
        CREATE OR REPLACE FUNCTION link_po_receipt() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            line purchase_order_lines%ROWTYPE;
            po_status TEXT;
        BEGIN
            IF NEW.kind = 'reversal' AND NEW.purchase_order_line_id IS NULL THEN
                SELECT purchase_order_line_id INTO NEW.purchase_order_line_id
                    FROM stock_movements WHERE id = NEW.reverses_id;
            END IF;
            IF NEW.purchase_order_line_id IS NULL THEN
                RETURN NEW;
            END IF;
            SELECT * INTO line FROM purchase_order_lines WHERE id = NEW.purchase_order_line_id;
            SELECT status INTO po_status FROM purchase_orders WHERE id = line.order_id;
            IF line.organization_id <> NEW.organization_id OR line.item_id <> NEW.item_id
               OR NEW.kind NOT IN ('receipt','reversal') THEN
                RAISE EXCEPTION 'a purchase order receipt must be a receipt of the ordered item'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.kind = 'receipt' AND po_status NOT IN ('issued','partially_received') THEN
                RAISE EXCEPTION 'purchase order is % and cannot receive stock', po_status
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_po_open_for_receipt';
            END IF;
            RETURN NEW;
        END;
        $$;
        CREATE TRIGGER trg_stock_movement_link_po BEFORE INSERT ON stock_movements
            FOR EACH ROW EXECUTE FUNCTION link_po_receipt();

        CREATE OR REPLACE FUNCTION apply_po_receipt() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            oid UUID;
            po_status TEXT;
        BEGIN
            IF NEW.purchase_order_line_id IS NULL THEN
                RETURN NULL;
            END IF;
            UPDATE purchase_order_lines
                SET received_quantity = received_quantity + NEW.quantity
                WHERE id = NEW.purchase_order_line_id
                RETURNING order_id INTO oid;
            SELECT status INTO po_status FROM purchase_orders WHERE id = oid FOR UPDATE;
            IF po_status IN ('issued','partially_received','received') THEN
                UPDATE purchase_orders SET status = CASE
                    WHEN NOT EXISTS (SELECT 1 FROM purchase_order_lines
                                     WHERE order_id = oid AND received_quantity < quantity)
                        THEN 'received'
                    WHEN EXISTS (SELECT 1 FROM purchase_order_lines
                                 WHERE order_id = oid AND received_quantity > 0)
                        THEN 'partially_received'
                    ELSE 'issued' END
                WHERE id = oid;
            END IF;
            RETURN NULL;
        END;
        $$;
        CREATE TRIGGER trg_stock_movement_apply_po AFTER INSERT ON stock_movements
            FOR EACH ROW EXECUTE FUNCTION apply_po_receipt();

        CREATE TRIGGER trg_purchase_requests_updated BEFORE UPDATE ON purchase_requests
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_quote_requests_updated BEFORE UPDATE ON quote_requests
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_purchase_orders_updated BEFORE UPDATE ON purchase_orders
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        CREATE TRIGGER trg_purchase_requests_no_delete BEFORE DELETE ON purchase_requests
            FOR EACH ROW EXECUTE FUNCTION reject_modification();
        CREATE TRIGGER trg_purchase_orders_no_delete BEFORE DELETE ON purchase_orders
            FOR EACH ROW EXECUTE FUNCTION reject_modification();
        CREATE TRIGGER trg_quote_requests_no_delete BEFORE DELETE ON quote_requests
            FOR EACH ROW EXECUTE FUNCTION reject_modification();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TRIGGER trg_stock_movement_apply_po ON stock_movements;
        DROP TRIGGER trg_stock_movement_link_po ON stock_movements;
        DROP INDEX ix_stock_movements_po_line;
        ALTER TABLE stock_movements DROP COLUMN purchase_order_line_id;
        DROP TABLE purchase_order_lines;
        DROP TABLE purchase_orders;
        DROP TABLE quote_lines;
        DROP TABLE quote_requests;
        DROP TABLE purchase_request_lines;
        DROP TABLE purchase_requests;
        DROP FUNCTION apply_po_receipt();
        DROP FUNCTION link_po_receipt();
        DROP FUNCTION check_quote_line();
        DROP FUNCTION guard_procurement_status();
        DROP FUNCTION guard_draft_lines();
        """
    )
