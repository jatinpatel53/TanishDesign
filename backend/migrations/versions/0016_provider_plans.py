"""Razorpay plan mapping (open decision 4: Razorpay chosen).

provider_plans: the payment provider's plan id for each of our plans. Razorpay subscriptions
    point at a Razorpay plan, created on the first checkout for that plan and reused after.
    Our plans are frozen once active, so a row is written once and never edited or deleted.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-01
"""

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE provider_plans (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            provider TEXT NOT NULL CHECK (provider ~ '^[a-z][a-z0-9_]{1,30}$'),
            plan_id UUID NOT NULL REFERENCES plans(id) ON DELETE RESTRICT,
            provider_plan_id TEXT NOT NULL CHECK (length(provider_plan_id) BETWEEN 1 AND 100),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (provider, plan_id),
            UNIQUE (provider, provider_plan_id)
        );

        CREATE OR REPLACE FUNCTION guard_provider_plan() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'provider plan mappings are never changed or deleted'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_provider_plan_immutable';
        END $$;
        CREATE TRIGGER trg_guard_provider_plan BEFORE UPDATE OR DELETE ON provider_plans
            FOR EACH ROW EXECUTE FUNCTION guard_provider_plan();
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE provider_plans;
        DROP FUNCTION guard_provider_plan();
        """
    )
