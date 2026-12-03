"""Platform owner books (Phase 9.5).

platform_books: single row naming the company (in this app) whose books hold the platform
    owner's accounts, and how subscriptions are taxed: GST rate and SAC code. The amount a company
    pays is the invoice total; GST is carved out of it. Nothing is posted until this is set.
platform_customers: the customer record, in the platform's books, for each paying company.
platform_payment_postings: one row per captured subscription payment, pointing at the GST invoice
    and receipt posted for it in the platform's books, or the error that stopped it (retried on
    the next sync).
platform_revenue_schedules: each subscription invoice's revenue, earned day by day over the
    period it pays for; `recognised` grows as revenue is moved from deferred to income.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-03
"""

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE platform_books (
            id BOOLEAN PRIMARY KEY DEFAULT true CHECK (id),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            gst_rate NUMERIC(5,2) NOT NULL CHECK (gst_rate >= 0 AND gst_rate <= 40),
            sac_code TEXT NOT NULL CHECK (sac_code ~ '^99[0-9]{4}$'),
            updated_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );

        CREATE TABLE platform_customers (
            tenant_organization_id UUID PRIMARY KEY REFERENCES organizations(id)
                ON DELETE RESTRICT,
            books_organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE RESTRICT
        );

        CREATE TABLE platform_payment_postings (
            payment_id UUID PRIMARY KEY REFERENCES payments(id) ON DELETE RESTRICT,
            books_organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            status TEXT NOT NULL CHECK (status IN ('posted','failed')),
            invoice_id UUID REFERENCES sales_invoices(id) ON DELETE RESTRICT,
            settlement_id UUID REFERENCES settlements(id) ON DELETE RESTRICT,
            error TEXT CHECK (length(error) <= 500),
            attempts INTEGER NOT NULL DEFAULT 1,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK ((status = 'posted') = (invoice_id IS NOT NULL AND settlement_id IS NOT NULL))
        );

        CREATE TABLE platform_revenue_schedules (
            invoice_id UUID PRIMARY KEY REFERENCES sales_invoices(id) ON DELETE RESTRICT,
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
            service_start DATE NOT NULL,
            service_end DATE NOT NULL,
            recognised NUMERIC(18,2) NOT NULL DEFAULT 0,
            recognised_through DATE,
            CHECK (service_end >= service_start),
            CHECK (recognised >= 0 AND recognised <= amount)
        );
        CREATE INDEX ix_platform_revenue_open ON platform_revenue_schedules(organization_id)
            WHERE recognised < amount;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE platform_revenue_schedules;
        DROP TABLE platform_payment_postings;
        DROP TABLE platform_customers;
        DROP TABLE platform_books;
        """
    )
