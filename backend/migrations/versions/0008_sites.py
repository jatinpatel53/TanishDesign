"""Sites (Phase 3.2): where a system is installed.

Extends the sites table from the initial schema with what a rooftop survey records: roof
type and usable area, grid connection (LT/HT, phase), the DISCOM consumer number and tariff,
average monthly consumption, notes and an archive status. A site always belongs to one
customer of the same organization (composite foreign key from the initial schema).

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE sites SET grid_connection_type = NULL
            WHERE grid_connection_type IS NOT NULL AND grid_connection_type NOT IN ('lt','ht');
        ALTER TABLE sites
            ADD CONSTRAINT sites_grid_connection_type_check
                CHECK (grid_connection_type IS NULL OR grid_connection_type IN ('lt','ht')),
            ADD COLUMN supply_phase TEXT
                CHECK (supply_phase IS NULL OR supply_phase IN ('single','three')),
            ADD COLUMN consumer_number TEXT,
            ADD COLUMN tariff_category TEXT,
            ADD COLUMN monthly_consumption_kwh NUMERIC(14,3)
                CHECK (monthly_consumption_kwh IS NULL OR monthly_consumption_kwh >= 0),
            ADD COLUMN roof_type TEXT
                CHECK (roof_type IS NULL OR roof_type IN
                    ('rcc_flat','metal_sheet','tiled','asbestos','ground','carport','other')),
            ADD COLUMN roof_area_m2 NUMERIC(12,2)
                CHECK (roof_area_m2 IS NULL OR roof_area_m2 >= 0),
            ADD COLUMN building_height_m NUMERIC(8,2)
                CHECK (building_height_m IS NULL OR building_height_m >= 0),
            ADD COLUMN notes TEXT,
            ADD COLUMN status TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active','archived')),
            ADD COLUMN created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD CONSTRAINT sites_lat_lng_together
                CHECK ((latitude IS NULL) = (longitude IS NULL));
        ALTER TABLE sites ALTER COLUMN timezone SET DEFAULT 'Asia/Kolkata';
        CREATE INDEX ix_sites_org_name ON sites(organization_id, lower(name), id);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX ix_sites_org_name;
        ALTER TABLE sites ALTER COLUMN timezone DROP DEFAULT;
        ALTER TABLE sites
            DROP CONSTRAINT sites_lat_lng_together,
            DROP COLUMN created_by, DROP COLUMN status, DROP COLUMN notes,
            DROP COLUMN building_height_m, DROP COLUMN roof_area_m2, DROP COLUMN roof_type,
            DROP COLUMN monthly_consumption_kwh, DROP COLUMN tariff_category,
            DROP COLUMN consumer_number, DROP COLUMN supply_phase,
            DROP CONSTRAINT sites_grid_connection_type_check;
        """
    )
