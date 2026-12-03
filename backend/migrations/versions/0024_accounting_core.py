"""Accounting engine, ledger core (Phase 9.1).

plans.accounting_tier: which accounting a plan includes: none, basic or advanced. It is not part of
    the frozen price and limits, so the platform owner can change it on an active plan. Existing
    plans start at basic so no company loses access.
accounting_settings: one row per company that has set up its books: legal name, GSTIN, GST state
    code, PAN, first date of the books and the lock date (nothing on or before it can be posted).
accounts: the company's chart of accounts. Every account has one of five types (asset,
    liability, equity, income, expense), a Schedule III style group and a kind that the app uses
    to find bank, cash, receivable, payable and tax accounts. Accounts the app posts to carry a
    system_key. Accounts are deactivated, never deleted; the type of an account that has postings
    cannot change.
journal_entries / journal_lines: the double-entry ledger that every tier writes to. Append-only:
    a mistake is corrected by a reversing entry, never by an edit. Lines can only be added in the
    transaction that made their entry, and at commit every entry must have at least two lines
    whose debits equal its credits (deferred constraint triggers), so even code that bypasses the
    API cannot leave the books out of balance.
accounting_sequences: the next number per company, series and financial year (JV/2026-27/00001).

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-03
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE plans ADD COLUMN accounting_tier TEXT NOT NULL DEFAULT 'basic'
            CHECK (accounting_tier IN ('none','basic','advanced'));

        CREATE TABLE accounting_settings (
            organization_id UUID PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
            legal_name TEXT NOT NULL CHECK (length(legal_name) BETWEEN 1 AND 160),
            gstin TEXT CHECK (gstin ~ '^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]Z[0-9A-Z]$'),
            gst_state_code CHAR(2) NOT NULL CHECK (gst_state_code ~ '^[0-9]{2}$'),
            pan TEXT CHECK (pan ~ '^[A-Z]{5}[0-9]{4}[A-Z]$'),
            gst_registration TEXT NOT NULL DEFAULT 'regular'
                CHECK (gst_registration IN ('regular','composition','unregistered')),
            base_currency CHAR(3) NOT NULL DEFAULT 'INR' CHECK (base_currency ~ '^[A-Z]{3}$'),
            books_start DATE NOT NULL,
            lock_date DATE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK (gstin IS NULL OR substr(gstin, 1, 2) = gst_state_code),
            CHECK (gst_registration = 'unregistered' OR gstin IS NOT NULL),
            CHECK (lock_date IS NULL OR lock_date >= books_start - 1)
        );
        CREATE TRIGGER trg_accounting_settings_updated_at BEFORE UPDATE ON accounting_settings
            FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE accounts (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            code TEXT NOT NULL CHECK (code ~ '^[0-9A-Z][0-9A-Z.-]{0,19}$'),
            name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
            type TEXT NOT NULL CHECK (type IN ('asset','liability','equity','income','expense')),
            group_name TEXT NOT NULL CHECK (length(group_name) BETWEEN 1 AND 80),
            kind TEXT NOT NULL DEFAULT 'general' CHECK (kind IN
                ('general','bank','cash','receivable','payable','tax','stock')),
            system_key TEXT CHECK (system_key ~ '^[a-z][a-z0-9_]{1,39}$'),
            parent_id UUID,
            is_active BOOLEAN NOT NULL DEFAULT true,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            UNIQUE (organization_id, code),
            UNIQUE (organization_id, system_key),
            FOREIGN KEY (parent_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT,
            CHECK (parent_id IS DISTINCT FROM id)
        );
        CREATE INDEX ix_accounts_org_type ON accounts(organization_id, type, code);

        CREATE OR REPLACE FUNCTION guard_account() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                IF EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
                    RAISE EXCEPTION 'accounts are deactivated, not deleted (%)', OLD.code
                        USING ERRCODE = 'restrict_violation';
                END IF;
                RETURN OLD;
            END IF;
            IF NEW.organization_id <> OLD.organization_id THEN
                RAISE EXCEPTION 'account % cannot move to another company', OLD.code
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.system_key IS DISTINCT FROM OLD.system_key THEN
                RAISE EXCEPTION 'system key of account % is fixed', OLD.code
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF (NEW.type <> OLD.type OR NEW.kind <> OLD.kind)
               AND (OLD.system_key IS NOT NULL
                    OR EXISTS (SELECT 1 FROM journal_lines WHERE account_id = OLD.id)) THEN
                RAISE EXCEPTION 'type of account % is fixed once it is used', OLD.code
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NOT NEW.is_active AND OLD.system_key IS NOT NULL THEN
                RAISE EXCEPTION 'account % is used by the app and stays active', OLD.code
                    USING ERRCODE = 'restrict_violation';
            END IF;
            NEW.updated_at := now();
            RETURN NEW;
        END $$;

        CREATE TABLE journal_entries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            number TEXT NOT NULL,
            entry_date DATE NOT NULL,
            narration TEXT CHECK (length(narration) <= 500),
            source_type TEXT NOT NULL CHECK (source_type ~ '^[a-z][a-z_]{1,29}$'),
            source_id UUID,
            reverses_id UUID,
            total NUMERIC(18,2) NOT NULL CHECK (total > 0),
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (id, organization_id),
            UNIQUE (organization_id, number),
            UNIQUE (reverses_id),
            FOREIGN KEY (reverses_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE RESTRICT,
            CHECK ((source_type = 'reversal') = (reverses_id IS NOT NULL))
        );
        CREATE INDEX ix_journal_entries_org_date
            ON journal_entries(organization_id, entry_date DESC, created_at DESC);
        CREATE INDEX ix_journal_entries_source ON journal_entries(source_type, source_id)
            WHERE source_id IS NOT NULL;

        CREATE TABLE journal_lines (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            entry_id UUID NOT NULL,
            organization_id UUID NOT NULL,
            line_no SMALLINT NOT NULL CHECK (line_no BETWEEN 1 AND 500),
            account_id UUID NOT NULL,
            debit NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (debit >= 0),
            credit NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (credit >= 0),
            description TEXT CHECK (length(description) <= 300),
            project_id UUID,
            UNIQUE (entry_id, line_no),
            CHECK ((debit = 0) <> (credit = 0)),
            FOREIGN KEY (entry_id, organization_id)
                REFERENCES journal_entries(id, organization_id) ON DELETE CASCADE,
            FOREIGN KEY (account_id, organization_id)
                REFERENCES accounts(id, organization_id) ON DELETE RESTRICT,
            FOREIGN KEY (project_id, organization_id)
                REFERENCES projects(id, organization_id) ON DELETE RESTRICT
        );
        CREATE INDEX ix_journal_lines_account ON journal_lines(account_id);
        CREATE INDEX ix_journal_lines_project ON journal_lines(project_id)
            WHERE project_id IS NOT NULL;

        CREATE TRIGGER trg_guard_account BEFORE UPDATE OR DELETE ON accounts
            FOR EACH ROW EXECUTE FUNCTION guard_account();

        -- Entries: stamped with the transaction time, inside the books, after the lock date,
        -- and never changed or deleted while the company exists.
        CREATE OR REPLACE FUNCTION guard_journal_entry() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE s accounting_settings%ROWTYPE;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                SELECT * INTO s FROM accounting_settings
                    WHERE organization_id = NEW.organization_id FOR SHARE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'books are not set up for this company'
                        USING ERRCODE = 'check_violation';
                END IF;
                IF NEW.entry_date < s.books_start THEN
                    RAISE EXCEPTION 'entry date % is before the books start (%)',
                        NEW.entry_date, s.books_start USING ERRCODE = 'check_violation';
                END IF;
                IF s.lock_date IS NOT NULL AND NEW.entry_date <= s.lock_date THEN
                    RAISE EXCEPTION 'books are locked up to %', s.lock_date
                        USING ERRCODE = 'check_violation';
                END IF;
                NEW.created_at := now();
                RETURN NEW;
            END IF;
            IF TG_OP = 'DELETE' THEN
                IF EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
                    RAISE EXCEPTION 'journal entries are reversed, not deleted (%)', OLD.number
                        USING ERRCODE = 'restrict_violation';
                END IF;
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'journal entry % is posted and cannot change', OLD.number
                USING ERRCODE = 'restrict_violation';
        END $$;
        CREATE TRIGGER trg_guard_journal_entry BEFORE INSERT OR UPDATE OR DELETE
            ON journal_entries FOR EACH ROW EXECUTE FUNCTION guard_journal_entry();

        CREATE OR REPLACE FUNCTION guard_journal_line() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF (SELECT created_at FROM journal_entries WHERE id = NEW.entry_id) <> now() THEN
                    RAISE EXCEPTION 'lines can only be added when their entry is posted'
                        USING ERRCODE = 'restrict_violation';
                END IF;
                RETURN NEW;
            END IF;
            IF TG_OP = 'DELETE' THEN
                IF EXISTS (SELECT 1 FROM organizations WHERE id = OLD.organization_id) THEN
                    RAISE EXCEPTION 'journal lines are never deleted'
                        USING ERRCODE = 'restrict_violation';
                END IF;
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'journal lines cannot change' USING ERRCODE = 'restrict_violation';
        END $$;
        CREATE TRIGGER trg_guard_journal_line BEFORE INSERT OR UPDATE OR DELETE
            ON journal_lines FOR EACH ROW EXECUTE FUNCTION guard_journal_line();

        -- At commit: every entry touched has two or more lines, debits = credits = total.
        CREATE OR REPLACE FUNCTION check_journal_balanced() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE eid UUID; n INTEGER; dr NUMERIC; cr NUMERIC; tot NUMERIC;
        BEGIN
            IF TG_TABLE_NAME = 'journal_entries' THEN
                eid := NEW.id;
            ELSE
                eid := NEW.entry_id;
            END IF;
            SELECT total INTO tot FROM journal_entries WHERE id = eid;
            IF NOT FOUND THEN
                RETURN NULL;
            END IF;
            SELECT count(*), coalesce(sum(debit), 0), coalesce(sum(credit), 0)
                INTO n, dr, cr FROM journal_lines WHERE entry_id = eid;
            IF n < 2 OR dr <> cr OR dr <> tot THEN
                RAISE EXCEPTION
                    'journal entry % does not balance (% lines, debit %, credit %, total %)',
                    eid, n, dr, cr, tot USING ERRCODE = 'check_violation';
            END IF;
            RETURN NULL;
        END $$;
        CREATE CONSTRAINT TRIGGER trg_journal_entry_balanced
            AFTER INSERT ON journal_entries DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION check_journal_balanced();
        CREATE CONSTRAINT TRIGGER trg_journal_line_balanced
            AFTER INSERT ON journal_lines DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION check_journal_balanced();

        CREATE TABLE accounting_sequences (
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            series TEXT NOT NULL CHECK (series ~ '^[A-Z]{2,6}$'),
            fiscal_year TEXT NOT NULL CHECK (fiscal_year ~ '^[0-9]{4}-[0-9]{2}$'),
            next_value INTEGER NOT NULL DEFAULT 1 CHECK (next_value >= 1),
            PRIMARY KEY (organization_id, series, fiscal_year)
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE accounting_sequences;
        DROP TABLE journal_lines;
        DROP TABLE journal_entries;
        DROP TABLE accounts;
        DROP TABLE accounting_settings;
        DROP FUNCTION check_journal_balanced();
        DROP FUNCTION guard_journal_line();
        DROP FUNCTION guard_journal_entry();
        DROP FUNCTION guard_account();
        ALTER TABLE plans DROP COLUMN accounting_tier;
        """
    )
