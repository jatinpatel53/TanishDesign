-- JNM Solar Design Cloud — starter PostgreSQL schema.
-- This is a minimal foundation, not the complete production schema.
-- Apply through Alembic migrations in the application; do not run manually in production.
-- Target: PostgreSQL 16 (Cloud SQL for PostgreSQL in hosted environments).
-- Applied by backend/migrations/versions/0001_initial_schema.py.
--
-- Conventions enforced here (see docs/DATABASE_AND_DATA_MODEL.md):
--   * Every tenant-owned table carries organization_id.
--   * Tenant-to-tenant foreign keys are composite (id, organization_id), so a row
--     can never reference another tenant's row.
--   * Approved/released records and audit events are immutable (triggers below).
--   * updated_at is maintained by trigger.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;

-- ---------------------------------------------------------------------------
-- Shared helpers
-- ---------------------------------------------------------------------------

CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION reject_modification() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% on % is not allowed: rows are append-only', TG_OP, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$;

-- ISO-format domains (format check only; validate against reference data in the app).
CREATE DOMAIN country_code AS CHAR(2) CHECK (VALUE ~ '^[A-Z]{2}$');
CREATE DOMAIN currency_code AS CHAR(3) CHECK (VALUE ~ '^[A-Z]{3}$');

-- ---------------------------------------------------------------------------
-- Identity and tenancy
-- ---------------------------------------------------------------------------

CREATE TABLE organizations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','suspended','closed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_organizations_updated_at BEFORE UPDATE ON organizations
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE organization_branding (
    organization_id UUID PRIMARY KEY REFERENCES organizations(id) ON DELETE RESTRICT,
    display_name TEXT,
    logo_object_key TEXT,
    primary_color TEXT CHECK (primary_color IS NULL OR primary_color ~ '^#[0-9A-Fa-f]{6}$'),
    accent_color TEXT CHECK (accent_color IS NULL OR accent_color ~ '^#[0-9A-Fa-f]{6}$'),
    contact_email TEXT,
    contact_phone TEXT,
    address TEXT,
    pdf_theme JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_organization_branding_updated_at BEFORE UPDATE ON organization_branding
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email CITEXT NOT NULL UNIQUE,          -- case-insensitive uniqueness
    full_name TEXT NOT NULL,
    password_hash TEXT,
    mfa_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'invited'
        CHECK (status IN ('invited','active','disabled','anonymized')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Users are never hard-deleted (audit history references them). A privacy deletion
-- request sets status = 'anonymized' and scrubs email/full_name/password_hash.
CREATE TRIGGER trg_users_updated_at BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Role list mirrors docs/PRODUCT_REQUIREMENTS.md section 2.
-- Open decision: replace with roles/permissions/membership_roles tables if
-- fine-grained permissions are needed (record the choice in an ADR).
CREATE TABLE memberships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    role TEXT NOT NULL CHECK (role IN (
        'owner','admin','engineer','sales','procurement','warehouse',
        'catalogue_editor','catalogue_approver','viewer')),
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('invited','active','revoked')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (organization_id, user_id)
);
CREATE INDEX ix_memberships_user ON memberships(user_id);
CREATE TRIGGER trg_memberships_updated_at BEFORE UPDATE ON memberships
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- JNM platform operators. Kept outside tenant memberships on purpose.
CREATE TABLE platform_admins (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,
    role TEXT NOT NULL CHECK (role IN ('platform_owner','platform_support','catalogue_governor')),
    granted_by UUID REFERENCES users(id) ON DELETE RESTRICT,
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at TIMESTAMPTZ
);

-- Time-boxed, justified platform access into a tenant (audited).
CREATE TABLE support_access_grants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    platform_user_id UUID NOT NULL REFERENCES platform_admins(user_id) ON DELETE RESTRICT,
    justification TEXT NOT NULL CHECK (length(trim(justification)) > 0),
    starts_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (expires_at > starts_at)
);
CREATE INDEX ix_support_access_org ON support_access_grants(organization_id, expires_at);

CREATE TABLE invitations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    email CITEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN (
        'owner','admin','engineer','sales','procurement','warehouse',
        'catalogue_editor','catalogue_approver','viewer')),
    token_hash TEXT NOT NULL UNIQUE,        -- store a hash, never the raw token
    invited_by UUID REFERENCES users(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','accepted','revoked','expired')),
    expires_at TIMESTAMPTZ NOT NULL,
    accepted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_invitations_pending
    ON invitations(organization_id, email) WHERE status = 'pending';

CREATE TABLE sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    token_hash TEXT NOT NULL UNIQUE,
    active_organization_id UUID REFERENCES organizations(id) ON DELETE RESTRICT,
    ip_address INET,
    user_agent TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);
CREATE INDEX ix_sessions_user ON sessions(user_id);

-- ---------------------------------------------------------------------------
-- Catalogue
-- ---------------------------------------------------------------------------

CREATE TABLE manufacturers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL UNIQUE,
    website_url TEXT,
    country_code country_code,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','inactive')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER trg_manufacturers_updated_at BEFORE UPDATE ON manufacturers
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE product_categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    parent_id UUID REFERENCES product_categories(id) ON DELETE RESTRICT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

-- owner_organization_id NULL = global platform catalogue record (read-only to tenants).
CREATE TABLE products (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    manufacturer_id UUID REFERENCES manufacturers(id) ON DELETE RESTRICT,
    category_id UUID NOT NULL REFERENCES product_categories(id) ON DELETE RESTRICT,
    model TEXT NOT NULL,
    mpn TEXT,
    normalized_mpn TEXT,
    sku TEXT,
    gtin TEXT CHECK (gtin IS NULL OR gtin ~ '^[0-9]{8,14}$'),
    country_of_origin country_code,
    hsn_code TEXT CHECK (hsn_code IS NULL OR hsn_code ~ '^[0-9]{4,8}$'),
    owner_organization_id UUID REFERENCES organizations(id) ON DELETE RESTRICT,
    lifecycle_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (lifecycle_status IN ('draft','active','discontinued','retired')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- An MPN only identifies a product together with its manufacturer.
    CHECK (normalized_mpn IS NULL OR manufacturer_id IS NOT NULL),
    CHECK ((mpn IS NULL) = (normalized_mpn IS NULL))
);
-- Duplicate detection: manufacturer + MPN, unique within owner scope
-- (global catalogue, or each tenant's private catalogue).
CREATE UNIQUE INDEX uq_products_global_mpn
    ON products(manufacturer_id, normalized_mpn)
    WHERE normalized_mpn IS NOT NULL AND owner_organization_id IS NULL;
CREATE UNIQUE INDEX uq_products_tenant_mpn
    ON products(owner_organization_id, manufacturer_id, normalized_mpn)
    WHERE normalized_mpn IS NOT NULL AND owner_organization_id IS NOT NULL;
-- SKU unique within owner scope.
CREATE UNIQUE INDEX uq_products_global_sku
    ON products(sku) WHERE sku IS NOT NULL AND owner_organization_id IS NULL;
CREATE UNIQUE INDEX uq_products_tenant_sku
    ON products(owner_organization_id, sku) WHERE sku IS NOT NULL AND owner_organization_id IS NOT NULL;
CREATE INDEX ix_products_category ON products(category_id);
CREATE INDEX ix_products_manufacturer ON products(manufacturer_id);
CREATE INDEX ix_products_owner ON products(owner_organization_id);
CREATE TRIGGER trg_products_updated_at BEFORE UPDATE ON products
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE product_specification_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id UUID NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft','in_review','approved','retired')),
    specification JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_reference TEXT,
    datasheet_object_key TEXT,
    effective_from DATE,
    effective_to DATE,
    approved_by UUID REFERENCES users(id) ON DELETE RESTRICT,
    approved_at TIMESTAMPTZ,
    created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (product_id, version_number),
    UNIQUE (id, product_id),               -- target for bom_lines composite FK
    CHECK (effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from),
    -- Approved/retired versions must carry approval metadata and a source.
    CHECK (status NOT IN ('approved','retired')
           OR (approved_by IS NOT NULL AND approved_at IS NOT NULL AND source_reference IS NOT NULL)),
    -- Separation of duties: the creator cannot approve their own version.
    CHECK (approved_by IS NULL OR created_by IS NULL OR approved_by <> created_by)
);
CREATE INDEX ix_spec_product_status ON product_specification_versions(product_id, status);
-- At most one current approved version per product.
CREATE UNIQUE INDEX uq_spec_one_approved
    ON product_specification_versions(product_id) WHERE status = 'approved';

-- Approved versions are immutable; the only allowed change is approved -> retired.
-- Retired versions are frozen. Neither may be deleted.
CREATE OR REPLACE FUNCTION guard_spec_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status IN ('approved','retired') THEN
            RAISE EXCEPTION 'cannot delete % specification version %', OLD.status, OLD.id
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status = 'retired' THEN
        RAISE EXCEPTION 'retired specification version % is immutable', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status = 'approved' THEN
        IF NEW.status <> 'retired'
           OR (to_jsonb(NEW) - 'status' - 'effective_to') <> (to_jsonb(OLD) - 'status' - 'effective_to') THEN
            RAISE EXCEPTION 'approved specification version % is immutable (only retirement is allowed)', OLD.id
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_spec_guard BEFORE UPDATE OR DELETE ON product_specification_versions
    FOR EACH ROW EXECUTE FUNCTION guard_spec_version();

-- ---------------------------------------------------------------------------
-- Sourcing
-- ---------------------------------------------------------------------------

-- organization_id NULL = platform-level supplier.
CREATE TABLE suppliers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    country_code country_code,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','inactive')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_suppliers_org ON suppliers(organization_id);
CREATE TRIGGER trg_suppliers_updated_at BEFORE UPDATE ON suppliers
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE supplier_offers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    supplier_id UUID NOT NULL REFERENCES suppliers(id) ON DELETE RESTRICT,
    product_id UUID NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
    region_code TEXT NOT NULL,
    currency_code currency_code NOT NULL,
    unit_price NUMERIC(18,6) NOT NULL CHECK (unit_price >= 0),
    moq NUMERIC(18,4) CHECK (moq IS NULL OR moq >= 0),
    lead_time_days INTEGER CHECK (lead_time_days IS NULL OR lead_time_days >= 0),
    valid_from TIMESTAMPTZ,
    valid_to TIMESTAMPTZ,
    availability_status TEXT NOT NULL DEFAULT 'unknown'
        CHECK (availability_status IN ('unknown','in_stock','limited','backorder','out_of_stock','discontinued')),
    source TEXT NOT NULL,                  -- where the price came from (quote ref, price list, import job)
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from)
);
CREATE INDEX ix_offers_product_region ON supplier_offers(product_id, region_code);
CREATE INDEX ix_offers_supplier ON supplier_offers(supplier_id);
CREATE TRIGGER trg_supplier_offers_updated_at BEFORE UPDATE ON supplier_offers
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ---------------------------------------------------------------------------
-- CRM and projects (tenant-owned: composite FKs block cross-tenant references)
-- ---------------------------------------------------------------------------

CREATE TABLE customers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    email CITEXT,
    phone TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, organization_id)
);
CREATE INDEX ix_customers_org ON customers(organization_id);
CREATE TRIGGER trg_customers_updated_at BEFORE UPDATE ON customers
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE sites (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    customer_id UUID NOT NULL,
    name TEXT NOT NULL,
    address_line1 TEXT,
    address_line2 TEXT,
    city TEXT,
    region TEXT,
    postal_code TEXT,
    country_code country_code,
    latitude NUMERIC(9,6) CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90),
    longitude NUMERIC(9,6) CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180),
    timezone TEXT,                         -- IANA name, e.g. Asia/Kolkata
    utility_name TEXT,                     -- DISCOM / utility
    grid_connection_type TEXT,
    sanctioned_load_kw NUMERIC(12,3) CHECK (sanctioned_load_kw IS NULL OR sanctioned_load_kw >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, organization_id),
    FOREIGN KEY (customer_id, organization_id)
        REFERENCES customers(id, organization_id) ON DELETE RESTRICT
);
CREATE INDEX ix_sites_org ON sites(organization_id);
CREATE INDEX ix_sites_customer ON sites(customer_id);
CREATE TRIGGER trg_sites_updated_at BEFORE UPDATE ON sites
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    customer_id UUID,
    site_id UUID,
    name TEXT NOT NULL,
    system_type TEXT NOT NULL CHECK (system_type IN ('grid_tied','hybrid','off_grid')),
    country_code country_code,
    currency_code currency_code,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft','active','on_hold','won','lost','completed','archived')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, organization_id),
    FOREIGN KEY (customer_id, organization_id)
        REFERENCES customers(id, organization_id) ON DELETE RESTRICT,
    FOREIGN KEY (site_id, organization_id)
        REFERENCES sites(id, organization_id) ON DELETE RESTRICT
);
CREATE INDEX ix_projects_org_created ON projects(organization_id, created_at DESC);
CREATE INDEX ix_projects_customer ON projects(customer_id);
CREATE INDEX ix_projects_site ON projects(site_id);
CREATE TRIGGER trg_projects_updated_at BEFORE UPDATE ON projects
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TABLE project_revisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    project_id UUID NOT NULL,
    revision_number INTEGER NOT NULL CHECK (revision_number > 0),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft','engineering_review','released','superseded')),
    design_data JSONB NOT NULL DEFAULT '{}'::jsonb,
    assumptions JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    released_at TIMESTAMPTZ,
    UNIQUE (project_id, revision_number),
    UNIQUE (id, organization_id),
    FOREIGN KEY (project_id, organization_id)
        REFERENCES projects(id, organization_id) ON DELETE RESTRICT,
    CHECK (status NOT IN ('released','superseded') OR released_at IS NOT NULL)
);
CREATE INDEX ix_project_revisions_org ON project_revisions(organization_id);
CREATE TRIGGER trg_project_revisions_updated_at BEFORE UPDATE ON project_revisions
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Released revisions are immutable; the only allowed change is released -> superseded.
CREATE OR REPLACE FUNCTION guard_project_revision() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status IN ('released','superseded') THEN
            RAISE EXCEPTION 'cannot delete % project revision %', OLD.status, OLD.id
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status = 'superseded' THEN
        RAISE EXCEPTION 'superseded project revision % is immutable', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status = 'released' THEN
        IF NEW.status <> 'superseded'
           OR (to_jsonb(NEW) - 'status' - 'updated_at') <> (to_jsonb(OLD) - 'status' - 'updated_at') THEN
            RAISE EXCEPTION 'released project revision % is immutable (only supersede is allowed)', OLD.id
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_project_revision_guard BEFORE UPDATE OR DELETE ON project_revisions
    FOR EACH ROW EXECUTE FUNCTION guard_project_revision();

-- ---------------------------------------------------------------------------
-- Engineering and BOM
-- ---------------------------------------------------------------------------

-- Calculation runs are append-only records of what the engine produced.
CREATE TABLE calculation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    project_revision_id UUID NOT NULL,
    engine_version TEXT NOT NULL,
    ruleset_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pass','warning','fail','incomplete','unsupported')),
    input_snapshot JSONB NOT NULL,
    output_snapshot JSONB NOT NULL,
    findings JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_by UUID REFERENCES users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (project_revision_id, organization_id)
        REFERENCES project_revisions(id, organization_id) ON DELETE RESTRICT
);
CREATE INDEX ix_calc_runs_revision ON calculation_runs(project_revision_id, created_at DESC);
CREATE INDEX ix_calc_runs_org ON calculation_runs(organization_id);
CREATE TRIGGER trg_calc_runs_append_only BEFORE UPDATE OR DELETE ON calculation_runs
    FOR EACH ROW EXECUTE FUNCTION reject_modification();

CREATE TABLE bom_headers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    project_revision_id UUID NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','released','superseded')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    released_at TIMESTAMPTZ,
    UNIQUE (id, organization_id),
    FOREIGN KEY (project_revision_id, organization_id)
        REFERENCES project_revisions(id, organization_id) ON DELETE RESTRICT,
    CHECK (status NOT IN ('released','superseded') OR released_at IS NOT NULL)
);
CREATE INDEX ix_bom_headers_revision ON bom_headers(project_revision_id);
CREATE INDEX ix_bom_headers_org ON bom_headers(organization_id);

CREATE OR REPLACE FUNCTION guard_bom_header() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status IN ('released','superseded') THEN
            RAISE EXCEPTION 'cannot delete % BOM %', OLD.status, OLD.id
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.status = 'superseded'
       OR (OLD.status = 'released'
           AND (NEW.status <> 'superseded' OR (to_jsonb(NEW) - 'status') <> (to_jsonb(OLD) - 'status'))) THEN
        RAISE EXCEPTION '% BOM % is immutable', OLD.status, OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_bom_header_guard BEFORE UPDATE OR DELETE ON bom_headers
    FOR EACH ROW EXECUTE FUNCTION guard_bom_header();

CREATE TABLE bom_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    bom_id UUID NOT NULL,
    product_id UUID NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
    product_specification_version_id UUID NOT NULL,
    description_snapshot TEXT NOT NULL,
    quantity NUMERIC(18,6) NOT NULL CHECK (quantity >= 0),
    unit_code TEXT NOT NULL,
    hsn_code_snapshot TEXT,
    provenance JSONB NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (id, organization_id),
    FOREIGN KEY (bom_id, organization_id)
        REFERENCES bom_headers(id, organization_id) ON DELETE RESTRICT,
    -- The spec version must belong to the referenced product.
    FOREIGN KEY (product_specification_version_id, product_id)
        REFERENCES product_specification_versions(id, product_id) ON DELETE RESTRICT
);
CREATE INDEX ix_bom_lines_bom ON bom_lines(bom_id);
CREATE INDEX ix_bom_lines_product ON bom_lines(product_id);

-- Frozen price for a BOM line at release (Gate E).
CREATE TABLE bom_price_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    bom_line_id UUID NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('supplier_offer','jnm_inventory','manual')),
    supplier_offer_id UUID REFERENCES supplier_offers(id) ON DELETE RESTRICT,
    source_reference TEXT,
    currency_code currency_code NOT NULL,
    unit_price NUMERIC(18,6) NOT NULL CHECK (unit_price >= 0),
    tax_rate_percent NUMERIC(7,4) CHECK (tax_rate_percent IS NULL OR tax_rate_percent >= 0),
    tax_inputs JSONB NOT NULL DEFAULT '{}'::jsonb,
    fx_rate NUMERIC(18,8) CHECK (fx_rate IS NULL OR fx_rate > 0),
    fx_source TEXT,
    price_valid_to TIMESTAMPTZ,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (bom_line_id, organization_id)
        REFERENCES bom_lines(id, organization_id) ON DELETE RESTRICT,
    CHECK (source_type <> 'supplier_offer' OR supplier_offer_id IS NOT NULL)
);
CREATE INDEX ix_bom_price_snapshots_line ON bom_price_snapshots(bom_line_id);
CREATE TRIGGER trg_bom_price_snapshots_append_only BEFORE UPDATE OR DELETE ON bom_price_snapshots
    FOR EACH ROW EXECUTE FUNCTION reject_modification();

-- Lines of a released/superseded BOM cannot be inserted, changed or deleted.
CREATE OR REPLACE FUNCTION guard_bom_line() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    header_status TEXT;
BEGIN
    SELECT status INTO header_status FROM bom_headers
        WHERE id = COALESCE(NEW.bom_id, OLD.bom_id);
    IF header_status IN ('released','superseded') THEN
        RAISE EXCEPTION 'lines of % BOM % are immutable', header_status, COALESCE(NEW.bom_id, OLD.bom_id)
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.bom_id <> OLD.bom_id THEN
        SELECT status INTO header_status FROM bom_headers WHERE id = OLD.bom_id;
        IF header_status IN ('released','superseded') THEN
            RAISE EXCEPTION 'cannot move a line out of % BOM %', header_status, OLD.bom_id
                USING ERRCODE = 'restrict_violation';
        END IF;
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$;
CREATE TRIGGER trg_bom_line_guard BEFORE INSERT OR UPDATE OR DELETE ON bom_lines
    FOR EACH ROW EXECUTE FUNCTION guard_bom_line();

-- ---------------------------------------------------------------------------
-- Audit (append-only)
-- ---------------------------------------------------------------------------

CREATE TABLE audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(id) ON DELETE RESTRICT,
    actor_user_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    acting_as_platform BOOLEAN NOT NULL DEFAULT FALSE,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id UUID,
    request_id TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_org_created ON audit_events(organization_id, created_at DESC);
CREATE INDEX ix_audit_resource ON audit_events(resource_type, resource_id);
CREATE TRIGGER trg_audit_append_only BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION reject_modification();
-- Also, in the migration that creates the application role:
--   REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM <app_role>;

-- ---------------------------------------------------------------------------
-- Not yet included (add in their phases): roles/permissions tables (if chosen in ADR),
-- customer_contacts, roof_surfaces/obstacles/module_layouts, engineering_rulesets,
-- engineering_approvals, documents, catalogue_import_jobs/rows, price_history,
-- warehouses/stock_movements, plans/subscriptions/invoices/payment_events.
-- Row-Level Security policies keyed on organization_id are recommended as
-- defense-in-depth once the app role and tenant-context setting are defined.
