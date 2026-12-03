"""Advanced books (Phase 9.3): credit and debit notes, and year-end close.

adjustment_notes / adjustment_note_lines: a credit note to a customer against an issued invoice
    (returns, discounts after sale, price corrections) or a debit note to a supplier against a
    posted bill (purchase returns, short supply). Each reverses part of the document's income or
    cost and its GST, and is posted when recorded (CN/2026-27/00001, DN/...). `applied` is the
    part set against the document's open balance; the rest stays on the party's account. A
    document can never be credited more than its total, and receipts plus credits never exceed
    it (database triggers, including the settlement allocation guard, replaced here).
fiscal_year_closes: one row per closed financial year, pointing at the closing entry that moves
    the year's income and expense balances to retained earnings.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-03
"""

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE adjustment_notes (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            number TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('credit','debit')),
            status TEXT NOT NULL DEFAULT 'posted' CHECK (status IN ('posted','cancelled')),
            invoice_id UUID,
            bill_id UUID,
            party_name TEXT NOT NULL CHECK (length(party_name) BETWEEN 1 AND 200),
            note_date DATE NOT NULL,
            reason TEXT NOT NULL
                CHECK (reason IN ('return','discount','price_change','deficiency','other')),
            supply_type TEXT NOT NULL CHECK (supply_type IN ('intra','inter')),
            gst_adjusted BOOLEAN NOT NULL,
            subtotal NUMERIC(18,2) NOT NULL CHECK (subtotal > 0),
            cgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (cgst >= 0),
            sgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (sgst >= 0),
            igst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (igst >= 0),
            total NUMERIC(18,2) NOT NULL CHECK (total > 0),
            applied NUMERIC(18,2) NOT NULL CHECK (applied >= 0),
            project_id UUID,
            notes TEXT CHECK (length(notes) <= 2000),
            journal_entry_id UUID NOT NULL,
            cancel_journal_entry_id UUID,
            cancel_reason TEXT CHECK (length(cancel_reason) <= 300),
            cancelled_at TIMESTAMPTZ,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            UNIQUE (organization_id, number),
            FOREIGN KEY (invoice_id, organization_id)
                REFERENCES sales_invoices(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (bill_id, organization_id)
                REFERENCES supplier_bills(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (project_id, organization_id)
                REFERENCES projects(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (cancel_journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            CHECK ((kind = 'credit') = (invoice_id IS NOT NULL)),
            CHECK ((kind = 'debit') = (bill_id IS NOT NULL)),
            CHECK (total = subtotal + cgst + sgst + igst),
            CHECK (igst = 0 OR (cgst = 0 AND sgst = 0)),
            CHECK (cgst = sgst),
            CHECK (applied <= total),
            CHECK ((status = 'cancelled') = (cancel_journal_entry_id IS NOT NULL)),
            CHECK ((status = 'cancelled') = (cancelled_at IS NOT NULL))
        );
        CREATE INDEX ix_adjustment_notes_invoice ON adjustment_notes(invoice_id)
            WHERE invoice_id IS NOT NULL;
        CREATE INDEX ix_adjustment_notes_bill ON adjustment_notes(bill_id)
            WHERE bill_id IS NOT NULL;
        CREATE INDEX ix_adjustment_notes_date ON adjustment_notes(organization_id, note_date);

        CREATE TABLE adjustment_note_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            note_id UUID NOT NULL,
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            line_no SMALLINT NOT NULL CHECK (line_no BETWEEN 1 AND 200),
            description TEXT NOT NULL CHECK (length(description) BETWEEN 1 AND 500),
            hsn_sac TEXT CHECK (hsn_sac ~ '^[0-9]{4,8}$'),
            taxable_value NUMERIC(18,2) NOT NULL CHECK (taxable_value > 0),
            gst_rate NUMERIC(5,2) NOT NULL CHECK (gst_rate >= 0 AND gst_rate <= 40),
            cgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (cgst >= 0),
            sgst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (sgst >= 0),
            igst NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (igst >= 0),
            account_id UUID NOT NULL,
            UNIQUE (note_id, line_no),
            FOREIGN KEY (note_id, organization_id)
                REFERENCES adjustment_notes(id, organization_id) ON DELETE CASCADE,
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT
        );

        CREATE TRIGGER trg_guard_adjustment_note BEFORE UPDATE OR DELETE ON adjustment_notes
            FOR EACH ROW EXECUTE FUNCTION guard_posted_document();

        CREATE OR REPLACE FUNCTION guard_adjustment_note_insert() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE doc_total NUMERIC; st TEXT; noted NUMERIC; used NUMERIC;
        BEGIN
            IF NEW.status <> 'posted' THEN
                RAISE EXCEPTION 'a note is posted when it is recorded'
                    USING ERRCODE = 'check_violation';
            END IF;
            IF NEW.kind = 'credit' THEN
                SELECT total, status INTO doc_total, st FROM sales_invoices
                    WHERE id = NEW.invoice_id FOR UPDATE;
                IF st <> 'issued' THEN
                    RAISE EXCEPTION 'a credit note needs an issued invoice'
                        USING ERRCODE = 'check_violation';
                END IF;
                SELECT coalesce(sum(a.amount), 0) INTO used FROM settlement_allocations a
                    JOIN settlements x ON x.id = a.settlement_id
                    WHERE a.invoice_id = NEW.invoice_id AND x.status = 'posted';
                SELECT coalesce(sum(total), 0) INTO noted FROM adjustment_notes
                    WHERE invoice_id = NEW.invoice_id AND status = 'posted';
                used := used + (SELECT coalesce(sum(applied), 0) FROM adjustment_notes
                    WHERE invoice_id = NEW.invoice_id AND status = 'posted');
            ELSE
                SELECT total, status INTO doc_total, st FROM supplier_bills
                    WHERE id = NEW.bill_id FOR UPDATE;
                IF st <> 'posted' THEN
                    RAISE EXCEPTION 'a debit note needs a posted bill'
                        USING ERRCODE = 'check_violation';
                END IF;
                SELECT coalesce(sum(a.amount), 0) INTO used FROM settlement_allocations a
                    JOIN settlements x ON x.id = a.settlement_id
                    WHERE a.bill_id = NEW.bill_id AND x.status = 'posted';
                SELECT coalesce(sum(total), 0) INTO noted FROM adjustment_notes
                    WHERE bill_id = NEW.bill_id AND status = 'posted';
                used := used + (SELECT coalesce(sum(applied), 0) FROM adjustment_notes
                    WHERE bill_id = NEW.bill_id AND status = 'posted');
            END IF;
            IF noted + NEW.total > doc_total THEN
                RAISE EXCEPTION 'notes are more than the document (% of %)',
                    noted + NEW.total, doc_total USING ERRCODE = 'check_violation';
            END IF;
            IF used + NEW.applied > doc_total THEN
                RAISE EXCEPTION 'receipts and credits are more than the document (% of %)',
                    used + NEW.applied, doc_total USING ERRCODE = 'check_violation';
            END IF;
            NEW.created_at := now();
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_adjustment_note_insert BEFORE INSERT ON adjustment_notes
            FOR EACH ROW EXECUTE FUNCTION guard_adjustment_note_insert();

        CREATE OR REPLACE FUNCTION guard_note_line() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF (SELECT created_at FROM adjustment_notes WHERE id = NEW.note_id) <> now() THEN
                    RAISE EXCEPTION 'lines can only be added when the note is recorded'
                        USING ERRCODE = 'restrict_violation';
                END IF;
                RETURN NEW;
            END IF;
            IF TG_OP = 'DELETE'
               AND NOT EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'note lines cannot change' USING ERRCODE = 'restrict_violation';
        END $$;
        CREATE TRIGGER trg_guard_note_line BEFORE INSERT OR UPDATE OR DELETE
            ON adjustment_note_lines FOR EACH ROW EXECUTE FUNCTION guard_note_line();

        CREATE TABLE fiscal_year_closes (
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            fiscal_year TEXT NOT NULL CHECK (fiscal_year ~ '^[0-9]{4}-[0-9]{2}$'),
            period_end DATE NOT NULL,
            journal_entry_id UUID,
            profit NUMERIC(18,2) NOT NULL,
            closed_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (organization_id, fiscal_year),
            FOREIGN KEY (journal_entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT
        );
        """
    )
    op.execute(NEW_ALLOCATION_GUARD)


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE fiscal_year_closes;
        DROP TABLE adjustment_note_lines;
        DROP TABLE adjustment_notes;
        DROP FUNCTION guard_note_line();
        DROP FUNCTION guard_adjustment_note_insert();
        """
    )
    op.execute(OLD_ALLOCATION_GUARD)


NEW_ALLOCATION_GUARD = """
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
                used := used + (SELECT coalesce(sum(applied), 0) FROM adjustment_notes
                    WHERE invoice_id = NEW.invoice_id AND status = 'posted');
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
                used := used + (SELECT coalesce(sum(applied), 0) FROM adjustment_notes
                    WHERE bill_id = NEW.bill_id AND status = 'posted');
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
"""

OLD_ALLOCATION_GUARD = """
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
"""
