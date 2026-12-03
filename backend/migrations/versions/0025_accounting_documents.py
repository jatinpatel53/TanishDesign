"""Accounting documents for Basic accounting (Phase 9.2).

sales_invoices / sales_invoice_lines: GST tax invoices (or bills of supply for composition and
    unregistered businesses). A draft can be edited or deleted. Issuing gives it the next number
    (INV/2026-27/00001), freezes it and posts it to the ledger; the only change after that is
    cancellation, which posts the reversal. Customer name, GSTIN and address are copied onto the
    invoice so later edits to the customer do not change an issued invoice.
supplier_bills / supplier_bill_lines: bills received from suppliers, optionally against a purchase
    order. Posted when recorded, cancelled by reversal. One bill per supplier invoice number.
expenses: money spent straight from a bank or cash account (rent, fuel, small purchases), with
    GST input credit when the vendor charged it and the company can claim it.
settlements / settlement_allocations: receipts from customers (direction 'in') and payments to
    suppliers ('out'), and how much of each is set against which invoice or bill. An invoice or
    bill can never be allocated more than its total, and a settlement never more than its amount
    (database triggers). What is not allocated stays on the party's account as an advance.

All of these are append-only once posted (database triggers), and each posted one points at its
journal entry.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-03
"""

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE sales_invoices (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            number TEXT,
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft','issued','cancelled')),
            kind TEXT NOT NULL DEFAULT 'tax_invoice'
                CHECK (kind IN ('tax_invoice','bill_of_supply')),
            customer_id UUID NOT NULL,
            project_id UUID,
            bom_id UUID,
            invoice_date DATE NOT NULL,
            due_date DATE,
            place_of_supply CHAR(2) NOT NULL CHECK (place_of_supply ~ '^[0-9]{2}$'),
            supply_type TEXT NOT NULL CHECK (supply_type IN ('intra','inter')),
            customer_name TEXT NOT NULL CHECK (length(customer_name) BETWEEN 1 AND 200),
            customer_gstin TEXT CHECK (customer_gstin ~ '^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$'),
            billing_address TEXT CHECK (length(billing_address) <= 500),
            subtotal NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (subtotal >= 0),
            cgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (cgst >= 0),
            sgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (sgst >= 0),
            igst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (igst >= 0),
            round_off NUMERIC(6,2) NOT NULL DEFAULT 0 CHECK (abs(round_off) < 1),
            total NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (total >= 0),
            notes TEXT CHECK (length(notes) <= 2000),
            journal_entry_id UUID,
            cancel_journal_entry_id UUID,
            cancel_reason TEXT CHECK (length(cancel_reason) <= 300),
            issued_at TIMESTAMPTZ,
            cancelled_at TIMESTAMPTZ,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            UNIQUE (organization_id, number),
            FOREIGN KEY (customer_id, organization_id)
                REFERENCES customers(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (project_id, organization_id)
                REFERENCES projects(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (bom_id, organization_id)
                REFERENCES bom_headers(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (cancel_journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            CHECK (total = subtotal + cgst + sgst + igst + round_off),
            CHECK (igst = 0 OR (cgst = 0 AND sgst = 0)),
            CHECK (cgst = sgst),
            CHECK (kind = 'tax_invoice' OR cgst + sgst + igst = 0),
            CHECK (due_date IS NULL OR due_date >= invoice_date),
            CHECK ((status = 'draft') = (number IS NULL)),
            CHECK ((status = 'draft') = (journal_entry_id IS NULL)),
            CHECK ((status = 'draft') = (issued_at IS NULL)),
            CHECK ((status = 'cancelled') = (cancel_journal_entry_id IS NOT NULL)),
            CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
        );
        CREATE INDEX ix_sales_invoices_org_date
            ON sales_invoices(organization_id, invoice_date DESC, created_at DESC);
        CREATE INDEX ix_sales_invoices_customer ON sales_invoices(organization_id, customer_id);
        CREATE INDEX ix_sales_invoices_project ON sales_invoices(project_id)
            WHERE project_id IS NOT NULL;

        CREATE TABLE sales_invoice_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            invoice_id UUID NOT NULL,
            organization_id UUID NOT NULL,
            line_no SMALLINT NOT NULL CHECK (line_no BETWEEN 1 AND 500),
            description TEXT NOT NULL CHECK (length(description) BETWEEN 1 AND 500),
            hsn_sac TEXT CHECK (hsn_sac ~ '^[0-9]{4,8}$'),
            quantity NUMERIC(18,3) NOT NULL CHECK (quantity > 0),
            unit_code TEXT NOT NULL CHECK (unit_code ~ '^[a-z]{1,10}$'),
            unit_price NUMERIC(18,2) NOT NULL CHECK (unit_price >= 0),
            discount_percent NUMERIC(5,2) NOT NULL DEFAULT 0
                CHECK (discount_percent BETWEEN 0 AND 100),
            taxable_value NUMERIC(18,2) NOT NULL CHECK (taxable_value >= 0),
            gst_rate NUMERIC(5,2) NOT NULL CHECK (gst_rate BETWEEN 0 AND 40),
            cgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (cgst >= 0),
            sgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (sgst >= 0),
            igst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (igst >= 0),
            account_id UUID NOT NULL,
            UNIQUE (invoice_id, line_no),
            FOREIGN KEY (invoice_id, organization_id)
                REFERENCES sales_invoices(id, organization_id) ON DELETE CASCADE,
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT,
            CHECK (igst = 0 OR (cgst = 0 AND sgst = 0))
        );

        CREATE TABLE supplier_bills (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            number TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'posted' CHECK (status IN ('posted','cancelled')),
            supplier_id UUID NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
            supplier_name TEXT NOT NULL CHECK (length(supplier_name) BETWEEN 1 AND 200),
            supplier_gstin TEXT CHECK (supplier_gstin ~ '^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$'),
            supplier_invoice_number TEXT NOT NULL
                CHECK (length(supplier_invoice_number) BETWEEN 1 AND 40),
            bill_date DATE NOT NULL,
            due_date DATE,
            purchase_order_id UUID,
            project_id UUID,
            supply_type TEXT NOT NULL CHECK (supply_type IN ('intra','inter')),
            itc_claimed BOOLEAN NOT NULL,
            subtotal NUMERIC(18,2) NOT NULL CHECK (subtotal >= 0),
            cgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (cgst >= 0),
            sgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (sgst >= 0),
            igst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (igst >= 0),
            round_off NUMERIC(6,2) NOT NULL DEFAULT 0 CHECK (abs(round_off) < 1),
            total NUMERIC(18,2) NOT NULL CHECK (total > 0),
            notes TEXT CHECK (length(notes) <= 2000),
            journal_entry_id UUID NOT NULL,
            cancel_journal_entry_id UUID,
            cancel_reason TEXT CHECK (length(cancel_reason) <= 300),
            cancelled_at TIMESTAMPTZ,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            UNIQUE (organization_id, number),
            UNIQUE (organization_id, supplier_id, supplier_invoice_number),
            FOREIGN KEY (organization_id, purchase_order_id)
                REFERENCES purchase_orders(organization_id, id) ON DELETE RESTRICT,
            FOREIGN KEY (project_id, organization_id)
                REFERENCES projects(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (cancel_journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            CHECK (total = subtotal + cgst + sgst + igst + round_off),
            CHECK (igst = 0 OR (cgst = 0 AND sgst = 0)),
            CHECK (cgst = sgst),
            CHECK (due_date IS NULL OR due_date >= bill_date),
            CHECK ((status = 'cancelled') = (cancel_journal_entry_id IS NOT NULL)),
            CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
        );
        CREATE INDEX ix_supplier_bills_org_date
            ON supplier_bills(organization_id, bill_date DESC, created_at DESC);

        CREATE TABLE supplier_bill_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            bill_id UUID NOT NULL,
            organization_id UUID NOT NULL,
            line_no SMALLINT NOT NULL CHECK (line_no BETWEEN 1 AND 500),
            description TEXT NOT NULL CHECK (length(description) BETWEEN 1 AND 500),
            hsn_sac TEXT CHECK (hsn_sac ~ '^[0-9]{4,8}$'),
            quantity NUMERIC(18,3) NOT NULL CHECK (quantity > 0),
            unit_price NUMERIC(18,2) NOT NULL CHECK (unit_price >= 0),
            taxable_value NUMERIC(18,2) NOT NULL CHECK (taxable_value >= 0),
            gst_rate NUMERIC(5,2) NOT NULL CHECK (gst_rate BETWEEN 0 AND 40),
            cgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (cgst >= 0),
            sgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (sgst >= 0),
            igst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (igst >= 0),
            account_id UUID NOT NULL,
            UNIQUE (bill_id, line_no),
            FOREIGN KEY (bill_id, organization_id)
                REFERENCES supplier_bills(id, organization_id) ON DELETE CASCADE,
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT
        );

        CREATE TABLE expenses (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            number TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'posted' CHECK (status IN ('posted','cancelled')),
            expense_date DATE NOT NULL,
            account_id UUID NOT NULL,
            paid_from_account_id UUID NOT NULL,
            vendor_name TEXT CHECK (length(vendor_name) <= 200),
            vendor_gstin TEXT CHECK (vendor_gstin ~ '^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$'),
            vendor_invoice_number TEXT CHECK (length(vendor_invoice_number) <= 40),
            hsn_sac TEXT CHECK (hsn_sac ~ '^[0-9]{4,8}$'),
            supply_type TEXT NOT NULL CHECK (supply_type IN ('intra','inter')),
            itc_claimed BOOLEAN NOT NULL,
            amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
            gst_rate NUMERIC(5,2) NOT NULL DEFAULT 0 CHECK (gst_rate BETWEEN 0 AND 40),
            cgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (cgst >= 0),
            sgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (sgst >= 0),
            igst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (igst >= 0),
            total NUMERIC(18,2) NOT NULL CHECK (total > 0),
            project_id UUID,
            attachment_file_id UUID,
            notes TEXT CHECK (length(notes) <= 2000),
            journal_entry_id UUID NOT NULL,
            cancel_journal_entry_id UUID,
            cancelled_at TIMESTAMPTZ,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            UNIQUE (organization_id, number),
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (paid_from_account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (project_id, organization_id)
                REFERENCES projects(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (attachment_file_id, organization_id)
                REFERENCES stored_files(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (cancel_journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            CHECK (total = amount + cgst + sgst + igst),
            CHECK (igst = 0 OR (cgst = 0 AND sgst = 0)),
            CHECK (cgst = sgst),
            CHECK ((status = 'cancelled') = (cancel_journal_entry_id IS NOT NULL)),
            CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
        );
        CREATE INDEX ix_expenses_org_date ON expenses(organization_id, expense_date DESC);

        CREATE TABLE settlements (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            number TEXT NOT NULL,
            direction TEXT NOT NULL CHECK (direction IN ('in','out')),
            status TEXT NOT NULL DEFAULT 'posted' CHECK (status IN ('posted','cancelled')),
            customer_id UUID,
            supplier_id UUID REFERENCES suppliers(id) ON DELETE RESTRICT,
            settle_date DATE NOT NULL,
            amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
            mode TEXT NOT NULL CHECK (mode IN
                ('cash','bank_transfer','upi','cheque','card','other')),
            account_id UUID NOT NULL,
            reference TEXT CHECK (length(reference) <= 80),
            notes TEXT CHECK (length(notes) <= 2000),
            journal_entry_id UUID NOT NULL,
            cancel_journal_entry_id UUID,
            cancelled_at TIMESTAMPTZ,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            UNIQUE (organization_id, number),
            FOREIGN KEY (customer_id, organization_id)
                REFERENCES customers(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (cancel_journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            CHECK ((direction = 'in') = (customer_id IS NOT NULL)),
            CHECK ((direction = 'out') = (supplier_id IS NOT NULL)),
            CHECK ((status = 'cancelled') = (cancel_journal_entry_id IS NOT NULL)),
            CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
        );
        CREATE INDEX ix_settlements_org_date
            ON settlements(organization_id, settle_date DESC, created_at DESC);
        CREATE INDEX ix_settlements_customer ON settlements(customer_id)
            WHERE customer_id IS NOT NULL;
        CREATE INDEX ix_settlements_supplier ON settlements(organization_id, supplier_id)
            WHERE supplier_id IS NOT NULL;

        CREATE TABLE settlement_allocations (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL,
            settlement_id UUID NOT NULL,
            invoice_id UUID,
            bill_id UUID,
            amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (settlement_id, invoice_id),
            UNIQUE (settlement_id, bill_id),
            FOREIGN KEY (settlement_id, organization_id)
                REFERENCES settlements(id, organization_id) ON DELETE CASCADE,
            FOREIGN KEY (invoice_id, organization_id)
                REFERENCES sales_invoices(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (bill_id, organization_id)
                REFERENCES supplier_bills(id, organization_id) ON DELETE RESTRICT,
            CHECK ((invoice_id IS NULL) <> (bill_id IS NULL))
        );
        CREATE INDEX ix_settlement_alloc_invoice ON settlement_allocations(invoice_id)
            WHERE invoice_id IS NOT NULL;
        CREATE INDEX ix_settlement_alloc_bill ON settlement_allocations(bill_id)
            WHERE bill_id IS NOT NULL;

        -- Invoices: drafts are free; issued ones only move to cancelled.
        CREATE OR REPLACE FUNCTION guard_sales_invoice() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF OLD.status <> 'draft'
                   AND EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
                    RAISE EXCEPTION 'invoice % is issued; cancel it instead', OLD.number
                        USING ERRCODE = 'restrict_violation';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.status = 'cancelled' THEN
                RAISE EXCEPTION 'invoice % is cancelled and cannot change', OLD.number
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.status = 'issued' AND NOT (
                NEW.status = 'cancelled'
                AND (to_jsonb(NEW) - ARRAY['status','cancel_journal_entry_id','cancel_reason',
                                            'cancelled_at','updated_at'])
                  = (to_jsonb(OLD) - ARRAY['status','cancel_journal_entry_id','cancel_reason',
                                            'cancelled_at','updated_at'])
            ) THEN
                RAISE EXCEPTION 'invoice % is issued and cannot change', OLD.number
                    USING ERRCODE = 'restrict_violation';
            END IF;
            NEW.updated_at := now();
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_sales_invoice BEFORE UPDATE OR DELETE ON sales_invoices
            FOR EACH ROW EXECUTE FUNCTION guard_sales_invoice();

        CREATE OR REPLACE FUNCTION guard_sales_invoice_line() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE st TEXT;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                SELECT status INTO st FROM sales_invoices WHERE id = NEW.invoice_id;
            ELSE
                SELECT status INTO st FROM sales_invoices WHERE id = OLD.invoice_id;
            END IF;
            IF st IS NOT NULL AND st <> 'draft' THEN
                RAISE EXCEPTION 'lines of an issued invoice cannot change'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_sales_invoice_line
            BEFORE INSERT OR UPDATE OR DELETE ON sales_invoice_lines
            FOR EACH ROW EXECUTE FUNCTION guard_sales_invoice_line();

        -- Bills, expenses and settlements: posted once; the only change is cancellation.
        CREATE OR REPLACE FUNCTION guard_posted_document() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
                    RAISE EXCEPTION '% % is posted; cancel it instead', TG_TABLE_NAME, OLD.number
                        USING ERRCODE = 'restrict_violation';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.status = 'cancelled' OR NOT (
                NEW.status = 'cancelled'
                AND (to_jsonb(NEW) - ARRAY['status','cancel_journal_entry_id','cancel_reason',
                                            'cancelled_at'])
                  = (to_jsonb(OLD) - ARRAY['status','cancel_journal_entry_id','cancel_reason',
                                            'cancelled_at'])
            ) THEN
                RAISE EXCEPTION '% % is posted and cannot change', TG_TABLE_NAME, OLD.number
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_supplier_bill BEFORE UPDATE OR DELETE ON supplier_bills
            FOR EACH ROW EXECUTE FUNCTION guard_posted_document();
        CREATE TRIGGER trg_guard_expense BEFORE UPDATE OR DELETE ON expenses
            FOR EACH ROW EXECUTE FUNCTION guard_posted_document();
        CREATE TRIGGER trg_guard_settlement BEFORE UPDATE OR DELETE ON settlements
            FOR EACH ROW EXECUTE FUNCTION guard_posted_document();

        CREATE OR REPLACE FUNCTION guard_bill_line() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF (SELECT created_at FROM supplier_bills WHERE id = NEW.bill_id) <> now() THEN
                    RAISE EXCEPTION 'lines can only be added when the bill is recorded'
                        USING ERRCODE = 'restrict_violation';
                END IF;
                RETURN NEW;
            END IF;
            IF TG_OP = 'DELETE'
               AND NOT EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'bill lines cannot change' USING ERRCODE = 'restrict_violation';
        END $$;
        CREATE TRIGGER trg_guard_bill_line BEFORE INSERT OR UPDATE OR DELETE
            ON supplier_bill_lines FOR EACH ROW EXECUTE FUNCTION guard_bill_line();

        -- Allocations: same party, live documents, never more than the invoice/bill total or the
        -- settlement amount. Written only when the settlement is recorded; never changed.
        CREATE OR REPLACE FUNCTION guard_settlement_allocation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE s settlements%ROWTYPE; used NUMERIC; doc_total NUMERIC; party UUID; st TEXT;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                IF TG_OP = 'DELETE'
                   AND NOT EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION 'allocations cannot change' USING ERRCODE = 'restrict_violation';
            END IF;
            SELECT * INTO s FROM settlements WHERE id = NEW.settlement_id FOR UPDATE;
            IF s.created_at <> now() OR s.status <> 'posted' THEN
                RAISE EXCEPTION 'allocations are made when the payment is recorded'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.invoice_id IS NOT NULL THEN
                IF s.direction <> 'in' THEN
                    RAISE EXCEPTION 'a payment to a supplier cannot settle an invoice'
                        USING ERRCODE = 'check_violation';
                END IF;
                SELECT total, customer_id, status INTO doc_total, party, st
                    FROM sales_invoices WHERE id = NEW.invoice_id FOR UPDATE;
                IF party <> s.customer_id OR st <> 'issued' THEN
                    RAISE EXCEPTION 'invoice is not an issued invoice of this customer'
                        USING ERRCODE = 'check_violation';
                END IF;
                SELECT coalesce(sum(a.amount), 0) INTO used FROM settlement_allocations a
                    JOIN settlements x ON x.id = a.settlement_id
                    WHERE a.invoice_id = NEW.invoice_id AND x.status = 'posted';
            ELSE
                IF s.direction <> 'out' THEN
                    RAISE EXCEPTION 'a receipt cannot settle a supplier bill'
                        USING ERRCODE = 'check_violation';
                END IF;
                SELECT total, supplier_id, status INTO doc_total, party, st
                    FROM supplier_bills WHERE id = NEW.bill_id FOR UPDATE;
                IF party <> s.supplier_id OR st <> 'posted' THEN
                    RAISE EXCEPTION 'bill is not a posted bill of this supplier'
                        USING ERRCODE = 'check_violation';
                END IF;
                SELECT coalesce(sum(a.amount), 0) INTO used FROM settlement_allocations a
                    JOIN settlements x ON x.id = a.settlement_id
                    WHERE a.bill_id = NEW.bill_id AND x.status = 'posted';
            END IF;
            IF used + NEW.amount > doc_total THEN
                RAISE EXCEPTION 'allocation is more than what is due (% of %)',
                    used + NEW.amount, doc_total USING ERRCODE = 'check_violation';
            END IF;
            SELECT coalesce(sum(amount), 0) INTO used FROM settlement_allocations
                WHERE settlement_id = NEW.settlement_id;
            IF used + NEW.amount > s.amount THEN
                RAISE EXCEPTION 'allocations are more than the payment (% of %)',
                    used + NEW.amount, s.amount USING ERRCODE = 'check_violation';
            END IF;
            NEW.created_at := now();
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_settlement_allocation
            BEFORE INSERT OR UPDATE OR DELETE ON settlement_allocations
            FOR EACH ROW EXECUTE FUNCTION guard_settlement_allocation();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE settlement_allocations;
        DROP TABLE settlements;
        DROP TABLE expenses;
        DROP TABLE supplier_bill_lines;
        DROP TABLE supplier_bills;
        DROP TABLE sales_invoice_lines;
        DROP TABLE sales_invoices;
        DROP FUNCTION guard_settlement_allocation();
        DROP FUNCTION guard_bill_line();
        DROP FUNCTION guard_posted_document();
        DROP FUNCTION guard_sales_invoice_line();
        DROP FUNCTION guard_sales_invoice();
        """
    )
