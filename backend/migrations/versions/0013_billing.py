"""Plans, subscriptions, limits, payments and verified webhooks (Phase 7.1-7.2).

platform_admins (from the initial schema) decides who may run billing: role platform_owner,
    not revoked. It is set from the command line only, never from the API.
plans: what a company can subscribe to: price per interval and limits (NULL limit = no limit).
    Once a plan is active its price, currency, interval and limits are frozen; make a new plan to
    change them. Plans are retired, never deleted.
subscriptions: at most one current subscription per company (trialing, active or past_due) and at
    most one open checkout (incomplete), with the period covered and the provider's reference.
payment_events: every webhook received, stored before it is processed. The provider's event id is
    unique, so a repeated delivery is recognised and not processed twice. Append-only apart from
    recording the processing outcome once.
payments: money received or attempted, one row per provider payment id; amounts never change after
    capture (refunds are separate rows).

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-30
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE plans (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            code TEXT NOT NULL UNIQUE CHECK (code ~ '^[a-z0-9][a-z0-9-]{1,39}$'),
            name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
            description TEXT,
            status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active','retired')),
            currency_code CHAR(3) NOT NULL CHECK (currency_code ~ '^[A-Z]{3}$'),
            price_amount NUMERIC(14,2) NOT NULL CHECK (price_amount >= 0),
            billing_interval TEXT NOT NULL CHECK (billing_interval IN ('month','year')),
            trial_days INTEGER NOT NULL DEFAULT 0 CHECK (trial_days BETWEEN 0 AND 90),
            max_members INTEGER CHECK (max_members > 0),
            max_active_projects INTEGER CHECK (max_active_projects > 0),
            max_documents_per_month INTEGER CHECK (max_documents_per_month > 0),
            is_default BOOLEAN NOT NULL DEFAULT false,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CHECK (NOT is_default OR status = 'active')
        );
        CREATE UNIQUE INDEX uq_plans_one_default ON plans((true)) WHERE is_default;

        CREATE OR REPLACE FUNCTION guard_plan() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'plans are retired, not deleted (%)', OLD.code
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.status <> 'draft' AND (
                NEW.code IS DISTINCT FROM OLD.code
                OR NEW.currency_code IS DISTINCT FROM OLD.currency_code
                OR NEW.price_amount IS DISTINCT FROM OLD.price_amount
                OR NEW.billing_interval IS DISTINCT FROM OLD.billing_interval
                OR NEW.max_members IS DISTINCT FROM OLD.max_members
                OR NEW.max_active_projects IS DISTINCT FROM OLD.max_active_projects
                OR NEW.max_documents_per_month IS DISTINCT FROM OLD.max_documents_per_month
            ) THEN
                RAISE EXCEPTION 'price and limits of plan % are frozen once active', OLD.code
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.status = 'retired' AND NEW.status <> 'retired' THEN
                RAISE EXCEPTION 'retired plan % cannot be reactivated', OLD.code
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.status = 'active' AND NEW.status = 'draft' THEN
                RAISE EXCEPTION 'active plan % cannot go back to draft', OLD.code
                    USING ERRCODE = 'restrict_violation';
            END IF;
            NEW.updated_at := now();
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_plan BEFORE UPDATE OR DELETE ON plans
            FOR EACH ROW EXECUTE FUNCTION guard_plan();

        CREATE TABLE subscriptions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            plan_id UUID NOT NULL REFERENCES plans(id) ON DELETE RESTRICT,
            status TEXT NOT NULL CHECK (status IN
                ('incomplete','trialing','active','past_due','cancelled','expired')),
            provider TEXT,
            provider_subscription_id TEXT,
            current_period_start TIMESTAMPTZ NOT NULL,
            current_period_end TIMESTAMPTZ NOT NULL,
            cancel_at_period_end BOOLEAN NOT NULL DEFAULT false,
            ended_at TIMESTAMPTZ,
            created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            lock_version INTEGER NOT NULL DEFAULT 1,
            UNIQUE (id, organization_id),
            UNIQUE (provider, provider_subscription_id),
            CHECK (current_period_end > current_period_start),
            CHECK ((provider IS NULL) = (provider_subscription_id IS NULL)),
            CHECK (status NOT IN ('cancelled','expired') OR ended_at IS NOT NULL)
        );
        CREATE UNIQUE INDEX uq_subscriptions_current ON subscriptions(organization_id)
            WHERE status IN ('trialing','active','past_due');
        CREATE UNIQUE INDEX uq_subscriptions_checkout ON subscriptions(organization_id)
            WHERE status = 'incomplete';
        CREATE INDEX ix_subscriptions_org ON subscriptions(organization_id, created_at DESC);

        CREATE OR REPLACE FUNCTION guard_subscription() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'subscriptions are kept as billing records (%)', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.status IN ('cancelled','expired') THEN
                RAISE EXCEPTION 'subscription % has ended and cannot change', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.organization_id <> OLD.organization_id OR NEW.plan_id <> OLD.plan_id THEN
                RAISE EXCEPTION 'subscription % cannot move to another company or plan', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            NEW.updated_at := now();
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_subscription BEFORE UPDATE OR DELETE ON subscriptions
            FOR EACH ROW EXECUTE FUNCTION guard_subscription();

        CREATE TABLE payment_events (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            provider TEXT NOT NULL,
            provider_event_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            organization_id UUID REFERENCES organizations(id) ON DELETE RESTRICT,
            payload JSONB NOT NULL,
            payload_sha256 TEXT NOT NULL,
            signed_at TIMESTAMPTZ NOT NULL,
            received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            outcome TEXT CHECK (outcome IN ('processed','ignored','failed')),
            error TEXT,
            processed_at TIMESTAMPTZ,
            UNIQUE (provider, provider_event_id),
            CHECK ((outcome IS NULL) = (processed_at IS NULL))
        );
        CREATE INDEX ix_payment_events_org ON payment_events(organization_id, received_at DESC);

        CREATE OR REPLACE FUNCTION guard_payment_event() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'payment events are never deleted (%)', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.provider <> OLD.provider OR NEW.provider_event_id <> OLD.provider_event_id
               OR NEW.event_type <> OLD.event_type OR NEW.payload <> OLD.payload
               OR NEW.payload_sha256 <> OLD.payload_sha256 OR NEW.signed_at <> OLD.signed_at
               OR NEW.received_at <> OLD.received_at THEN
                RAISE EXCEPTION 'payment event % is stored as received', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.outcome IN ('processed','ignored') THEN
                RAISE EXCEPTION 'payment event % was already handled', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_payment_event BEFORE UPDATE OR DELETE ON payment_events
            FOR EACH ROW EXECUTE FUNCTION guard_payment_event();

        CREATE TABLE payments (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
            subscription_id UUID,
            provider TEXT NOT NULL,
            provider_payment_id TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'charge' CHECK (kind IN ('charge','refund')),
            status TEXT NOT NULL CHECK (status IN ('pending','captured','failed','refunded')),
            amount NUMERIC(14,2) NOT NULL CHECK (amount >= 0),
            currency_code CHAR(3) NOT NULL CHECK (currency_code ~ '^[A-Z]{3}$'),
            period_start TIMESTAMPTZ,
            period_end TIMESTAMPTZ,
            failure_reason TEXT,
            paid_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (provider, provider_payment_id),
            FOREIGN KEY (subscription_id, organization_id)
                REFERENCES subscriptions(id, organization_id) ON DELETE RESTRICT,
            CHECK (status <> 'captured' OR paid_at IS NOT NULL)
        );
        CREATE INDEX ix_payments_org ON payments(organization_id, created_at DESC);

        CREATE OR REPLACE FUNCTION guard_payment() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'payments are never deleted (%)', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.organization_id <> OLD.organization_id OR NEW.provider <> OLD.provider
               OR NEW.provider_payment_id <> OLD.provider_payment_id OR NEW.kind <> OLD.kind THEN
                RAISE EXCEPTION 'payment % cannot be moved', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.status IN ('captured','refunded') AND (NEW.amount <> OLD.amount
               OR NEW.currency_code <> OLD.currency_code) THEN
                RAISE EXCEPTION 'amount of captured payment % is frozen', OLD.id
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF OLD.status IN ('captured','refunded','failed')
               AND NEW.status NOT IN (OLD.status, 'refunded') THEN
                RAISE EXCEPTION 'payment % cannot go from % to %', OLD.id, OLD.status, NEW.status
                    USING ERRCODE = 'restrict_violation';
            END IF;
            NEW.updated_at := now();
            RETURN NEW;
        END $$;
        CREATE TRIGGER trg_guard_payment BEFORE UPDATE OR DELETE ON payments
            FOR EACH ROW EXECUTE FUNCTION guard_payment();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE payments;
        DROP FUNCTION guard_payment();
        DROP TABLE payment_events;
        DROP FUNCTION guard_payment_event();
        DROP TABLE subscriptions;
        DROP FUNCTION guard_subscription();
        DROP TABLE plans;
        DROP FUNCTION guard_plan();
        """
    )
