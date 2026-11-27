"""Catalogue core: tenant-owned manufacturers, review workflow columns, datasheet link to
stored_files, one open draft per product, and the seeded category list.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

CATEGORIES = [
    ("pv_module", "PV module"),
    ("string_inverter", "String inverter"),
    ("microinverter", "Microinverter"),
    ("hybrid_inverter", "Hybrid inverter"),
    ("battery", "Battery"),
    ("mounting_structure", "Mounting structure"),
    ("dc_cable", "DC cable"),
    ("ac_cable", "AC cable"),
    ("connector", "Connector"),
    ("protection_device", "Protection device (isolator, SPD, fuse, MCB)"),
    ("combiner_box", "Combiner / junction box"),
    ("meter", "Meter"),
    ("earthing", "Earthing"),
    ("accessory", "Accessory"),
]


def upgrade() -> None:
    op.execute(
        """
        -- Manufacturers: NULL owner = global record; otherwise private to one organization,
        -- so one tenant's names never block or reveal another's.
        ALTER TABLE manufacturers
            ADD COLUMN owner_organization_id UUID REFERENCES organizations(id) ON DELETE RESTRICT;
        ALTER TABLE manufacturers DROP CONSTRAINT manufacturers_normalized_name_key;
        CREATE UNIQUE INDEX uq_manufacturers_global_name
            ON manufacturers(normalized_name) WHERE owner_organization_id IS NULL;
        CREATE UNIQUE INDEX uq_manufacturers_tenant_name
            ON manufacturers(owner_organization_id, normalized_name)
            WHERE owner_organization_id IS NOT NULL;

        -- Specification versions: datasheets are stored_files rows, not raw object keys.
        ALTER TABLE product_specification_versions DROP COLUMN datasheet_object_key;
        ALTER TABLE product_specification_versions
            ADD COLUMN datasheet_file_id UUID REFERENCES stored_files(id) ON DELETE RESTRICT,
            ADD COLUMN last_edited_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD COLUMN submitted_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD COLUMN submitted_at TIMESTAMPTZ,
            ADD COLUMN review_note TEXT,
            ADD CONSTRAINT ck_spec_reviewer_separate CHECK (
                approved_by IS NULL
                OR ((last_edited_by IS NULL OR approved_by <> last_edited_by)
                    AND (submitted_by IS NULL OR approved_by <> submitted_by))
            );
        -- At most one version being worked on (draft or in review) per product.
        CREATE UNIQUE INDEX uq_spec_one_open
            ON product_specification_versions(product_id) WHERE status IN ('draft','in_review');
        CREATE INDEX ix_products_owner_created ON products(owner_organization_id, created_at DESC);
        """
    )
    op.get_bind().execute(
        sa.text(
            "INSERT INTO product_categories (code, name) VALUES (:code, :name) "
            "ON CONFLICT DO NOTHING"
        ),
        [{"code": code, "name": name} for code, name in CATEGORIES],
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS ix_products_owner_created;
        DROP INDEX IF EXISTS uq_spec_one_open;
        ALTER TABLE product_specification_versions
            DROP CONSTRAINT ck_spec_reviewer_separate,
            DROP COLUMN review_note, DROP COLUMN submitted_at, DROP COLUMN submitted_by,
            DROP COLUMN last_edited_by, DROP COLUMN datasheet_file_id,
            ADD COLUMN datasheet_object_key TEXT;
        DROP INDEX uq_manufacturers_tenant_name;
        DROP INDEX uq_manufacturers_global_name;
        ALTER TABLE manufacturers DROP COLUMN owner_organization_id;
        ALTER TABLE manufacturers ADD CONSTRAINT manufacturers_normalized_name_key
            UNIQUE (normalized_name);
        """
    )
