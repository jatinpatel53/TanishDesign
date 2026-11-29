"""Projects (Phase 3.3): a solar system proposal for one customer site, with revisions.

Extends the projects table from the initial schema with a per-organization number (shown as
PRJ-0001), a target capacity, notes and the creator. A project's site must belong to the
project's customer (enforced by a composite foreign key onto sites).

project_revisions gets a lock_version for optimistic concurrency, so autosave from two
browser tabs cannot silently overwrite each other, and a partial unique index so a project
has at most one open (draft or engineering_review) revision at a time. The guard trigger
from the initial schema keeps released revisions immutable.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-29
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE sites ADD CONSTRAINT uq_sites_id_customer UNIQUE (id, customer_id);
        ALTER TABLE projects
            ADD COLUMN number INTEGER CHECK (number IS NULL OR number > 0),
            ADD COLUMN target_capacity_kwp NUMERIC(12,3)
                CHECK (target_capacity_kwp IS NULL OR target_capacity_kwp > 0),
            ADD COLUMN notes TEXT,
            ADD COLUMN created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD CONSTRAINT uq_projects_org_number UNIQUE (organization_id, number),
            ADD CONSTRAINT projects_site_needs_customer
                CHECK (site_id IS NULL OR customer_id IS NOT NULL),
            ADD CONSTRAINT fk_projects_site_customer FOREIGN KEY (site_id, customer_id)
                REFERENCES sites(id, customer_id) ON DELETE RESTRICT;
        CREATE INDEX ix_projects_org_number ON projects(organization_id, number DESC);
        ALTER TABLE project_revisions
            ADD COLUMN lock_version INTEGER NOT NULL DEFAULT 1 CHECK (lock_version > 0),
            ADD COLUMN submitted_at TIMESTAMPTZ,
            ADD COLUMN released_by UUID REFERENCES users(id) ON DELETE RESTRICT,
            ADD COLUMN release_note TEXT;
        CREATE UNIQUE INDEX uq_project_revisions_open ON project_revisions(project_id)
            WHERE status IN ('draft','engineering_review');
        CREATE UNIQUE INDEX uq_project_revisions_released ON project_revisions(project_id)
            WHERE status = 'released';
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX uq_project_revisions_released;
        DROP INDEX uq_project_revisions_open;
        ALTER TABLE project_revisions
            DROP COLUMN release_note, DROP COLUMN released_by,
            DROP COLUMN submitted_at, DROP COLUMN lock_version;
        DROP INDEX ix_projects_org_number;
        ALTER TABLE projects
            DROP CONSTRAINT fk_projects_site_customer,
            DROP CONSTRAINT projects_site_needs_customer,
            DROP CONSTRAINT uq_projects_org_number,
            DROP COLUMN created_by, DROP COLUMN notes,
            DROP COLUMN target_capacity_kwp, DROP COLUMN number;
        ALTER TABLE sites DROP CONSTRAINT uq_sites_id_customer;
        """
    )
