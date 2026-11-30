"""Engineering check runs (Phase 5.2).

calculation_runs comes from the initial schema and is append-only (a trigger rejects UPDATE and
DELETE). This adds what a run must record to be reproducible: the kind of calculation, the
ruleset id and method, the assumptions, the request as the user sent it (so a batch job can run
it again), where the run came from, and the run it repeats.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-30
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE calculation_runs
            ADD COLUMN calculation_type TEXT NOT NULL DEFAULT 'string_check'
                CHECK (calculation_type IN ('string_check')),
            ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'none',
            ADD COLUMN method TEXT NOT NULL DEFAULT 'none',
            ADD COLUMN assumptions JSONB NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN request JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN origin TEXT NOT NULL DEFAULT 'api' CHECK (origin IN ('api','batch')),
            ADD COLUMN rerun_of UUID REFERENCES calculation_runs(id) ON DELETE RESTRICT,
            ADD CONSTRAINT uq_calc_runs_id_org UNIQUE (id, organization_id);
        ALTER TABLE calculation_runs
            ALTER COLUMN calculation_type DROP DEFAULT,
            ALTER COLUMN ruleset_id DROP DEFAULT,
            ALTER COLUMN method DROP DEFAULT;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE calculation_runs
            DROP CONSTRAINT uq_calc_runs_id_org,
            DROP COLUMN rerun_of, DROP COLUMN origin, DROP COLUMN request,
            DROP COLUMN assumptions, DROP COLUMN method, DROP COLUMN ruleset_id,
            DROP COLUMN calculation_type;
        """
    )
