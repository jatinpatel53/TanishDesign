"""Supplier marketplace (ADR-0004).

organizations.kind: 'company' (buys, designs, everything so far) or 'supplier' (sells on the
    marketplace). Set at sign-up and never changed.
supplier_profiles: a supplier's legal details, the platform owner's approval, and the Razorpay
    Route linked account its money is paid out to. One supplier account per GSTIN.
market_settings: one row; the platform's margin (commission_bps, 300 = 3 %), GST on that margin,
    and the GST TCS / income-tax TDS the platform withholds from suppliers as e-commerce operator.
market_listings: a supplier's price (INR, before GST) for one catalogue product.
market_rfqs / _lines / _invites: a company's request for quotation and the suppliers invited.
market_proposals / _lines: one supplier's answer to one RFQ.
market_orders / _lines: one order from one company to one supplier. All amounts are fixed when
    the order is made (trigger), and the totals must add up (CHECKs). Lines never change.
market_payment_events: marketplace payment webhooks, stored once per provider event id.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-03
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE organizations ADD COLUMN kind TEXT NOT NULL DEFAULT 'company'
            CONSTRAINT ck_organizations_kind CHECK (kind IN ('company','supplier'));

        CREATE FUNCTION guard_organization_kind() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.kind <> OLD.kind THEN
                RAISE EXCEPTION 'an organization''s kind never changes'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_organizations_kind';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_organization_kind BEFORE UPDATE OF kind ON organizations
            FOR EACH ROW EXECUTE FUNCTION guard_organization_kind();

        CREATE TABLE supplier_profiles (
            organization_id UUID PRIMARY KEY REFERENCES organizations(id) ON DELETE RESTRICT,
            legal_name TEXT NOT NULL CHECK (length(legal_name) BETWEEN 1 AND 200),
            gstin TEXT NOT NULL CHECK (gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'),
            contact_email CITEXT NOT NULL CHECK (length(contact_email) <= 254),
            contact_phone TEXT NOT NULL CHECK (length(contact_phone) BETWEEN 6 AND 40),
            address TEXT NOT NULL CHECK (length(address) BETWEEN 1 AND 1000),
            about TEXT CHECK (length(about) <= 2000),
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','approved','rejected','suspended')),
            review_note TEXT CHECK (length(review_note) <= 500),
            reviewed_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            reviewed_at TIMESTAMPTZ,
            payout_account_id TEXT CHECK (payout_account_id ~ '^[A-Za-z0-9_]{3,64}$'),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX uq_supplier_profiles_gstin ON supplier_profiles(gstin);
        CREATE TRIGGER trg_supplier_profiles_updated BEFORE UPDATE ON supplier_profiles
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE market_settings (
            id BOOLEAN PRIMARY KEY DEFAULT true CHECK (id),
            commission_bps INTEGER NOT NULL DEFAULT 300 CHECK (commission_bps BETWEEN 0 AND 5000),
            fee_gst_bps INTEGER NOT NULL DEFAULT 1800 CHECK (fee_gst_bps BETWEEN 0 AND 10000),
            gst_tcs_bps INTEGER NOT NULL DEFAULT 50 CHECK (gst_tcs_bps BETWEEN 0 AND 1000),
            income_tax_tds_bps INTEGER NOT NULL DEFAULT 10
                CHECK (income_tax_tds_bps BETWEEN 0 AND 1000),
            auto_release_days INTEGER NOT NULL DEFAULT 7 CHECK (auto_release_days BETWEEN 1 AND 60),
            updated_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        INSERT INTO market_settings (id) VALUES (true);
        CREATE TRIGGER trg_market_settings_updated BEFORE UPDATE ON market_settings
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE market_listings (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            supplier_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            product_id UUID NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
            unit_price NUMERIC(14,2) NOT NULL CHECK (unit_price > 0),
            gst_rate_bps INTEGER NOT NULL CHECK (gst_rate_bps BETWEEN 0 AND 4000),
            min_order_qty NUMERIC(14,3) NOT NULL DEFAULT 1 CHECK (min_order_qty > 0),
            stock_qty NUMERIC(14,3) CHECK (stock_qty >= 0),
            lead_time_days INTEGER CHECK (lead_time_days BETWEEN 0 AND 365),
            note TEXT CHECK (length(note) <= 1000),
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused')),
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX uq_market_listings ON market_listings(supplier_id, product_id);
        CREATE INDEX ix_market_listings_product ON market_listings(product_id)
            WHERE status = 'active';
        CREATE TRIGGER trg_market_listings_updated BEFORE UPDATE ON market_listings
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE SEQUENCE market_rfq_number_seq START 1001;
        CREATE TABLE market_rfqs (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            number INTEGER NOT NULL UNIQUE DEFAULT nextval('market_rfq_number_seq'),
            buyer_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
            delivery_location TEXT NOT NULL CHECK (length(delivery_location) BETWEEN 1 AND 200),
            needed_by DATE,
            closes_at TIMESTAMPTZ NOT NULL,
            note TEXT CHECK (length(note) <= 2000),
            status TEXT NOT NULL DEFAULT 'open'
                CHECK (status IN ('open','awarded','closed','cancelled')),
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        ALTER SEQUENCE market_rfq_number_seq OWNED BY market_rfqs.number;
        CREATE INDEX ix_market_rfqs_buyer ON market_rfqs(buyer_id, created_at DESC);
        CREATE TRIGGER trg_market_rfqs_updated BEFORE UPDATE ON market_rfqs
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE market_rfq_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            rfq_id UUID NOT NULL REFERENCES market_rfqs(id) ON DELETE RESTRICT,
            line_no INTEGER NOT NULL CHECK (line_no BETWEEN 1 AND 200),
            product_id UUID NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
            quantity NUMERIC(14,3) NOT NULL CHECK (quantity > 0),
            note TEXT CHECK (length(note) <= 500),
            UNIQUE (rfq_id, line_no),
            UNIQUE (rfq_id, product_id)
        );

        CREATE TABLE market_rfq_invites (
            rfq_id UUID NOT NULL REFERENCES market_rfqs(id) ON DELETE RESTRICT,
            supplier_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            invited_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (rfq_id, supplier_id)
        );
        CREATE INDEX ix_market_rfq_invites_supplier
            ON market_rfq_invites(supplier_id, invited_at DESC);

        CREATE TABLE market_proposals (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            rfq_id UUID NOT NULL REFERENCES market_rfqs(id) ON DELETE RESTRICT,
            supplier_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            status TEXT NOT NULL DEFAULT 'submitted'
                CHECK (status IN ('submitted','withdrawn','accepted','lost')),
            valid_until DATE NOT NULL,
            lead_time_days INTEGER CHECK (lead_time_days BETWEEN 0 AND 365),
            note TEXT CHECK (length(note) <= 2000),
            submitted_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (rfq_id, supplier_id),
            FOREIGN KEY (rfq_id, supplier_id) REFERENCES market_rfq_invites(rfq_id, supplier_id)
        );
        CREATE TRIGGER trg_market_proposals_updated BEFORE UPDATE ON market_proposals
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE market_proposal_lines (
            proposal_id UUID NOT NULL REFERENCES market_proposals(id) ON DELETE CASCADE,
            rfq_line_id UUID NOT NULL REFERENCES market_rfq_lines(id) ON DELETE RESTRICT,
            unit_price NUMERIC(14,2) NOT NULL CHECK (unit_price > 0),
            gst_rate_bps INTEGER NOT NULL CHECK (gst_rate_bps BETWEEN 0 AND 4000),
            PRIMARY KEY (proposal_id, rfq_line_id)
        );

        CREATE SEQUENCE market_order_number_seq START 1001;
        CREATE TABLE market_orders (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            number INTEGER NOT NULL UNIQUE DEFAULT nextval('market_order_number_seq'),
            buyer_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            supplier_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            proposal_id UUID UNIQUE REFERENCES market_proposals(id) ON DELETE RESTRICT,
            status TEXT NOT NULL DEFAULT 'awaiting_payment' CHECK (status IN (
                'awaiting_payment','paid','accepted','shipped','disputed','delivered',
                'settled','cancelled','refunded')),
            currency_code TEXT NOT NULL DEFAULT 'INR' CHECK (currency_code = 'INR'),
            delivery_address TEXT NOT NULL CHECK (length(delivery_address) BETWEEN 1 AND 1000),
            contact_name TEXT NOT NULL CHECK (length(contact_name) BETWEEN 1 AND 200),
            contact_phone TEXT NOT NULL CHECK (length(contact_phone) BETWEEN 6 AND 40),
            buyer_note TEXT CHECK (length(buyer_note) <= 1000),
            commission_bps INTEGER NOT NULL,
            fee_gst_bps INTEGER NOT NULL,
            gst_tcs_bps INTEGER NOT NULL,
            income_tax_tds_bps INTEGER NOT NULL,
            goods_amount NUMERIC(14,2) NOT NULL CHECK (goods_amount > 0),
            goods_gst NUMERIC(14,2) NOT NULL CHECK (goods_gst >= 0),
            fee_amount NUMERIC(14,2) NOT NULL CHECK (fee_amount >= 0),
            fee_gst NUMERIC(14,2) NOT NULL CHECK (fee_gst >= 0),
            total_amount NUMERIC(14,2) NOT NULL,
            tcs_amount NUMERIC(14,2) NOT NULL CHECK (tcs_amount >= 0),
            tds_amount NUMERIC(14,2) NOT NULL CHECK (tds_amount >= 0),
            payout_amount NUMERIC(14,2) NOT NULL CHECK (payout_amount > 0),
            provider TEXT NOT NULL,
            payment_link_id TEXT,
            payment_url TEXT,
            payment_expires_at TIMESTAMPTZ NOT NULL,
            payment_id TEXT UNIQUE,
            paid_at TIMESTAMPTZ,
            accepted_at TIMESTAMPTZ,
            shipped_at TIMESTAMPTZ,
            shipment_note TEXT CHECK (length(shipment_note) <= 500),
            dispute_note TEXT CHECK (length(dispute_note) <= 1000),
            disputed_at TIMESTAMPTZ,
            delivered_at TIMESTAMPTZ,
            transfer_id TEXT,
            settle_error TEXT CHECK (length(settle_error) <= 500),
            settled_at TIMESTAMPTZ,
            refund_id TEXT,
            refunded_at TIMESTAMPTZ,
            cancelled_at TIMESTAMPTZ,
            cancel_reason TEXT CHECK (length(cancel_reason) <= 500),
            created_by UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_market_orders_parties CHECK (buyer_id <> supplier_id),
            CONSTRAINT ck_market_orders_total
                CHECK (total_amount = goods_amount + goods_gst + fee_amount + fee_gst),
            CONSTRAINT ck_market_orders_payout
                CHECK (payout_amount = goods_amount + goods_gst - tcs_amount - tds_amount),
            CONSTRAINT ck_market_orders_paid
                CHECK (status IN ('awaiting_payment','cancelled') OR payment_id IS NOT NULL),
            CONSTRAINT ck_market_orders_settled
                CHECK (status <> 'settled' OR transfer_id IS NOT NULL),
            CONSTRAINT ck_market_orders_refunded
                CHECK (status <> 'refunded' OR refund_id IS NOT NULL)
        );
        ALTER SEQUENCE market_order_number_seq OWNED BY market_orders.number;
        CREATE INDEX ix_market_orders_buyer ON market_orders(buyer_id, created_at DESC);
        CREATE INDEX ix_market_orders_supplier ON market_orders(supplier_id, created_at DESC);
        CREATE INDEX ix_market_orders_open ON market_orders(status, created_at)
            WHERE status IN ('awaiting_payment','shipped','delivered');
        CREATE TRIGGER trg_market_orders_updated BEFORE UPDATE ON market_orders
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE FUNCTION guard_market_order() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'marketplace orders are never deleted'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_market_orders_kept';
            END IF;
            IF (NEW.buyer_id, NEW.supplier_id, NEW.proposal_id, NEW.commission_bps,
                NEW.fee_gst_bps, NEW.gst_tcs_bps, NEW.income_tax_tds_bps, NEW.goods_amount,
                NEW.goods_gst, NEW.fee_amount, NEW.fee_gst, NEW.total_amount, NEW.tcs_amount,
                NEW.tds_amount, NEW.payout_amount, NEW.created_by, NEW.created_at)
               IS DISTINCT FROM
               (OLD.buyer_id, OLD.supplier_id, OLD.proposal_id, OLD.commission_bps,
                OLD.fee_gst_bps, OLD.gst_tcs_bps, OLD.income_tax_tds_bps, OLD.goods_amount,
                OLD.goods_gst, OLD.fee_amount, OLD.fee_gst, OLD.total_amount, OLD.tcs_amount,
                OLD.tds_amount, OLD.payout_amount, OLD.created_by, OLD.created_at) THEN
                RAISE EXCEPTION 'an order''s parties and amounts are fixed when it is made'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_market_orders_kept';
            END IF;
            IF OLD.payment_id IS NOT NULL AND NEW.payment_id IS DISTINCT FROM OLD.payment_id
               OR OLD.transfer_id IS NOT NULL AND NEW.transfer_id IS DISTINCT FROM OLD.transfer_id
               OR OLD.refund_id IS NOT NULL AND NEW.refund_id IS DISTINCT FROM OLD.refund_id THEN
                RAISE EXCEPTION 'payment references are written once'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_market_orders_kept';
            END IF;
            IF OLD.status IN ('settled','refunded','cancelled') AND NEW.status <> OLD.status
               AND NOT (OLD.status = 'cancelled' AND NEW.status = 'refunded') THEN
                RAISE EXCEPTION 'a finished order cannot be reopened'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_market_orders_kept';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_market_order BEFORE UPDATE OR DELETE ON market_orders
            FOR EACH ROW EXECUTE FUNCTION guard_market_order();

        CREATE TABLE market_order_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            order_id UUID NOT NULL REFERENCES market_orders(id) ON DELETE RESTRICT,
            line_no INTEGER NOT NULL CHECK (line_no BETWEEN 1 AND 200),
            product_id UUID NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
            description TEXT NOT NULL CHECK (length(description) BETWEEN 1 AND 300),
            hsn_code TEXT,
            listing_id UUID REFERENCES market_listings(id) ON DELETE RESTRICT,
            quantity NUMERIC(14,3) NOT NULL CHECK (quantity > 0),
            unit_price NUMERIC(14,2) NOT NULL CHECK (unit_price > 0),
            gst_rate_bps INTEGER NOT NULL CHECK (gst_rate_bps BETWEEN 0 AND 4000),
            goods_amount NUMERIC(14,2) NOT NULL,
            goods_gst NUMERIC(14,2) NOT NULL,
            fee_amount NUMERIC(14,2) NOT NULL,
            UNIQUE (order_id, line_no)
        );

        CREATE FUNCTION guard_market_order_line() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'order lines never change'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_market_order_lines_kept';
        END $$;
        CREATE TRIGGER trg_guard_market_order_line BEFORE UPDATE OR DELETE ON market_order_lines
            FOR EACH ROW EXECUTE FUNCTION guard_market_order_line();

        CREATE TABLE market_payment_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            provider TEXT NOT NULL,
            provider_event_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            order_id UUID REFERENCES market_orders(id) ON DELETE RESTRICT,
            payload JSONB NOT NULL,
            payload_sha256 TEXT NOT NULL,
            signed_at TIMESTAMPTZ NOT NULL,
            received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            outcome TEXT CHECK (outcome IN ('processed','ignored','failed')),
            error TEXT,
            processed_at TIMESTAMPTZ,
            UNIQUE (provider, provider_event_id)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE market_payment_events;
        DROP TABLE market_order_lines;
        DROP FUNCTION guard_market_order_line();
        DROP TABLE market_orders;
        DROP FUNCTION guard_market_order();
        DROP TABLE market_proposal_lines;
        DROP TABLE market_proposals;
        DROP TABLE market_rfq_invites;
        DROP TABLE market_rfq_lines;
        DROP TABLE market_rfqs;
        DROP TABLE market_listings;
        DROP TABLE market_settings;
        DROP TABLE supplier_profiles;
        DROP TRIGGER trg_guard_organization_kind ON organizations;
        DROP FUNCTION guard_organization_kind();
        ALTER TABLE organizations DROP COLUMN kind;
        """
    )
