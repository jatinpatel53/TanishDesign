"""GST returns (Phase 9.4): filing frequency, composition rate and filed returns.

accounting_settings.gst_filing: 'monthly' or 'quarterly' (QRMP). NULL until the company says,
    so returns are not prepared on a guess.
accounting_settings.composition_rate: the composition tax rate (for example 1.00 for traders and
    manufacturers, 6.00 for some services). NULL until given; CMP-08 needs it.
gst_returns: one row per return the company has filed on the GST portal (GSTR-1, GSTR-1A,
    GSTR-3B, CMP-08, GSTR-9, GSTR-9C), with its period, ARN and a snapshot of what the app
    prepared. A filed GSTR-1 or CMP-08 locks sales documents dated in its period; 'amending'
    reopens a GSTR-1 for GSTR-1A until the period's GSTR-3B is filed.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-03
"""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE accounting_settings
            ADD COLUMN gst_filing TEXT CHECK (gst_filing IN ('monthly','quarterly')),
            ADD COLUMN composition_rate NUMERIC(4,2)
                CHECK (composition_rate > 0 AND composition_rate <= 10);

        CREATE TABLE gst_returns (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            return_type TEXT NOT NULL
                CHECK (return_type IN ('GSTR1','GSTR1A','GSTR3B','CMP08','GSTR9','GSTR9C')),
            period TEXT NOT NULL CHECK (period ~ '^([0-9]{6}|[0-9]{4}-[0-9]{2})$'),
            period_start DATE NOT NULL,
            period_end DATE NOT NULL,
            status TEXT NOT NULL DEFAULT 'filed' CHECK (status IN ('filed','amending')),
            arn TEXT CHECK (arn ~ '^[A-Z0-9]{10,20}$'),
            filed_on DATE NOT NULL,
            summary JSONB NOT NULL,
            filed_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (organization_id, return_type, period),
            CHECK (period_end >= period_start),
            CHECK (status = 'filed' OR return_type = 'GSTR1')
        );
        CREATE INDEX ix_gst_returns_range ON gst_returns(organization_id, period_start);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE gst_returns;
        ALTER TABLE accounting_settings DROP COLUMN composition_rate, DROP COLUMN gst_filing;
        """
    )
