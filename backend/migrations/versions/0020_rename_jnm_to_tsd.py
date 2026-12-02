"""Rename JNM stock to TSD (Tanish Solar Design) stock.

Renames what migration 0017 created: the two tables, bom_lines.jnm_item_id, the constraints,
index, triggers and guard function, and the stored price source 'jnm_inventory' (in bom_lines
and in the append-only bom_price_snapshots, whose CHECK came from the initial schema).

Released BOM lines and price snapshots are guarded against change; their guard triggers are
switched off only for the duration of the value rename, inside this migration's transaction.
Audit events are not touched: the log is append-only, so events written before this migration
keep their jnm_stock.* action names.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-02
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def _guard_function(prefix: str, label: str) -> str:
    return f"""
        CREATE FUNCTION guard_{prefix}_access() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION '{label} stock grants are never deleted; revoke instead'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_{prefix}_access_kept';
            END IF;
            IF OLD.revoked_at IS NOT NULL
               OR NEW.organization_id <> OLD.organization_id
               OR NEW.granted_by <> OLD.granted_by
               OR NEW.granted_at <> OLD.granted_at
               OR NEW.note IS DISTINCT FROM OLD.note THEN
                RAISE EXCEPTION 'a {label} stock grant can only be revoked, once'
                    USING ERRCODE = 'check_violation', CONSTRAINT = 'ck_{prefix}_access_kept';
            END IF;
            RETURN NEW;
        END $$;
    """


def _rename(old: str, new: str, old_label: str, new_label: str) -> str:
    # Built only from the fixed names below, never from input.
    return f"""
        ALTER TABLE {old}_stock_settings RENAME TO {new}_stock_settings;
        ALTER TRIGGER trg_{old}_stock_settings_updated ON {new}_stock_settings
            RENAME TO trg_{new}_stock_settings_updated;

        ALTER TABLE {old}_stock_access RENAME TO {new}_stock_access;
        ALTER TABLE {new}_stock_access
            RENAME CONSTRAINT ck_{old}_access_revoked TO ck_{new}_access_revoked;
        ALTER INDEX uq_{old}_access_open RENAME TO uq_{new}_access_open;
        DROP TRIGGER trg_guard_{old}_access ON {new}_stock_access;
        DROP FUNCTION guard_{old}_access();
        {_guard_function(new, new_label)}
        CREATE TRIGGER trg_guard_{new}_access BEFORE UPDATE OR DELETE ON {new}_stock_access
            FOR EACH ROW EXECUTE FUNCTION guard_{new}_access();

        ALTER TABLE bom_lines DISABLE TRIGGER trg_bom_line_guard;
        ALTER TABLE bom_price_snapshots DISABLE TRIGGER trg_bom_price_snapshots_append_only;

        ALTER TABLE bom_lines DROP CONSTRAINT ck_bom_line_{old};
        ALTER TABLE bom_lines DROP CONSTRAINT bom_lines_price_source_check;
        ALTER TABLE bom_price_snapshots DROP CONSTRAINT bom_price_snapshots_source_type_check;

        ALTER TABLE bom_lines RENAME COLUMN {old}_item_id TO {new}_item_id;
        UPDATE bom_lines SET price_source = '{new}_inventory'
            WHERE price_source = '{old}_inventory';
        UPDATE bom_price_snapshots
            SET source_type = '{new}_inventory',
                source_reference = regexp_replace(
                    source_reference, '^{old_label} stock', '{new_label} stock')
            WHERE source_type = '{old}_inventory';

        ALTER TABLE bom_lines
            ADD CONSTRAINT bom_lines_price_source_check
                CHECK (price_source IN ('supplier_offer','manual','{new}_inventory')),
            ADD CONSTRAINT ck_bom_line_{new}
                CHECK (price_source IS DISTINCT FROM '{new}_inventory'
                       OR {new}_item_id IS NOT NULL);
        ALTER TABLE bom_price_snapshots
            ADD CONSTRAINT bom_price_snapshots_source_type_check
                CHECK (source_type IN ('supplier_offer','{new}_inventory','manual'));

        ALTER TABLE bom_price_snapshots ENABLE TRIGGER trg_bom_price_snapshots_append_only;
        ALTER TABLE bom_lines ENABLE TRIGGER trg_bom_line_guard;
    """  # noqa: S608


def upgrade() -> None:
    op.execute(_rename("jnm", "tsd", "JNM", "TSD"))


def downgrade() -> None:
    op.execute(_rename("tsd", "jnm", "TSD", "JNM"))
