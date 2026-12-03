"""ORM mappings for tables created by migrations. The SQL schema is the source of truth;
these classes only map it. Never create tables from these models."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    FetchedValue,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT, INET, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES: tuple[str, ...] = (
    "owner",
    "admin",
    "engineer",
    "sales",
    "procurement",
    "warehouse",
    "catalogue_editor",
    "catalogue_approver",
    "viewer",
)


class Base(DeclarativeBase):
    pass


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=text("now()"))


class Organization(Base):
    __tablename__ = "organizations"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    # 'company' or 'supplier' (marketplace seller, ADR-0004). Never changes (database trigger).
    kind: Mapped[str] = mapped_column(Text, server_default="company")
    created_at: Mapped[datetime] = _ts()


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _pk()
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    full_name: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str | None] = mapped_column(Text)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    status: Mapped[str] = mapped_column(Text, server_default="invited")
    created_at: Mapped[datetime] = _ts()


class Membership(Base):
    __tablename__ = "memberships"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    created_at: Mapped[datetime] = _ts()


class UserSession(Base):
    __tablename__ = "sessions"
    id: Mapped[uuid.UUID] = _pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    active_organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    ip_address: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    last_seen_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[uuid.UUID] = _pk()
    email: Mapped[str] = mapped_column(CITEXT)
    ip_address: Mapped[str | None] = mapped_column(INET)
    succeeded: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = _ts()


class Invitation(Base):
    __tablename__ = "invitations"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    email: Mapped[str] = mapped_column(CITEXT)
    role: Mapped[str] = mapped_column(Text)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    invited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()


class AuditEvent(Base):
    """Append-only: a database trigger rejects UPDATE and DELETE. Write through
    app.audit.record() so the request ID and actor are always filled in."""

    __tablename__ = "audit_events"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    acting_as_platform: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    action: Mapped[str] = mapped_column(Text)
    resource_type: Mapped[str] = mapped_column(Text)
    resource_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    request_id: Mapped[str | None] = mapped_column(Text)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = _ts()


class StoredFile(Base):
    """Metadata for one object in the private files bucket. Usable only when status='ready'."""

    __tablename__ = "stored_files"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    purpose: Mapped[str] = mapped_column(Text)
    object_key: Mapped[str] = mapped_column(Text, unique=True)
    original_filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    md5_base64: Mapped[str | None] = mapped_column(Text)
    crc32c_base64: Mapped[str | None] = mapped_column(Text)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Manufacturer(Base):
    __tablename__ = "manufacturers"
    id: Mapped[uuid.UUID] = _pk()
    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text)
    website_url: Mapped[str | None] = mapped_column(Text)
    country_code: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    owner_organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    created_at: Mapped[datetime] = _ts()


class ProductCategory(Base):
    __tablename__ = "product_categories"
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class Product(Base):
    """Stable identity. owner_organization_id NULL = global record (read-only to tenants)."""

    __tablename__ = "products"
    id: Mapped[uuid.UUID] = _pk()
    manufacturer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("manufacturers.id"))
    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("product_categories.id"))
    model: Mapped[str] = mapped_column(Text)
    mpn: Mapped[str | None] = mapped_column(Text)
    normalized_mpn: Mapped[str | None] = mapped_column(Text)
    sku: Mapped[str | None] = mapped_column(Text)
    gtin: Mapped[str | None] = mapped_column(Text)
    country_of_origin: Mapped[str | None] = mapped_column(Text)
    hsn_code: Mapped[str | None] = mapped_column(Text)
    owner_organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    lifecycle_status: Mapped[str] = mapped_column(Text, server_default="draft")
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class SpecVersion(Base):
    """Technical data revision. Approved versions are frozen by a database trigger."""

    __tablename__ = "product_specification_versions"
    id: Mapped[uuid.UUID] = _pk()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    version_number: Mapped[int] = mapped_column()
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    specification: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    source_reference: Mapped[str | None] = mapped_column(Text)
    datasheet_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_files.id"))
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    last_edited_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class Supplier(Base):
    """organization_id NULL = platform supplier (read-only to tenants)."""

    __tablename__ = "suppliers"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text)
    country_code: Mapped[str | None] = mapped_column(Text)
    website_url: Mapped[str | None] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    gstin: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class SupplierOffer(Base):
    """A price for one product from one supplier, region and currency over a time interval.
    Price fields are immutable (database trigger); a new price is a replacement offer."""

    __tablename__ = "supplier_offers"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("suppliers.id"))
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    region_code: Mapped[str] = mapped_column(Text)
    currency_code: Mapped[str] = mapped_column(Text)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    tax_included: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    moq: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    availability_status: Mapped[str] = mapped_column(Text, server_default="unknown")
    source: Mapped[str] = mapped_column(Text)
    supplier_sku: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    replaces_offer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("supplier_offers.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class ImportJob(Base):
    """One import of one uploaded file. Rows are staged; nothing is created until publish."""

    __tablename__ = "catalogue_import_jobs"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stored_files.id"), unique=True)
    kind: Mapped[str] = mapped_column(Text, server_default="products")
    status: Mapped[str] = mapped_column(Text)
    file_sha256: Mapped[str | None] = mapped_column(Text)
    importer_version: Mapped[str] = mapped_column(Text)
    columns: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    total_rows: Mapped[int] = mapped_column(Integer, server_default="0")
    valid_rows: Mapped[int] = mapped_column(Integer, server_default="0")
    error_rows: Mapped[int] = mapped_column(Integer, server_default="0")
    duplicate_rows: Mapped[int] = mapped_column(Integer, server_default="0")
    created_rows: Mapped[int] = mapped_column(Integer, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    published_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportRow(Base):
    __tablename__ = "catalogue_import_rows"
    id: Mapped[uuid.UUID] = _pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue_import_jobs.id"))
    row_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    raw: Mapped[dict[str, str]] = mapped_column(JSONB)
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    errors: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    duplicate_of_product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id"))
    duplicate_of_row: Mapped[int | None] = mapped_column(Integer)
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id"))


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    name: Mapped[str] = mapped_column(Text)
    customer_type: Mapped[str] = mapped_column(Text, server_default="residential")
    email: Mapped[str | None] = mapped_column(CITEXT)
    phone: Mapped[str | None] = mapped_column(Text)
    gstin: Mapped[str | None] = mapped_column(Text)
    address_line1: Mapped[str | None] = mapped_column(Text)
    address_line2: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(Text)
    country_code: Mapped[str] = mapped_column(Text, server_default="IN")
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class CustomerContact(Base):
    __tablename__ = "customer_contacts"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(Text)
    designation: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(CITEXT)
    phone: Mapped[str | None] = mapped_column(Text)
    is_primary: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Site(Base):
    __tablename__ = "sites"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(Text)
    address_line1: Mapped[str | None] = mapped_column(Text)
    address_line2: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(Text)
    country_code: Mapped[str | None] = mapped_column(Text)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    timezone: Mapped[str | None] = mapped_column(Text, server_default="Asia/Kolkata")
    utility_name: Mapped[str | None] = mapped_column(Text)
    grid_connection_type: Mapped[str | None] = mapped_column(Text)
    sanctioned_load_kw: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    supply_phase: Mapped[str | None] = mapped_column(Text)
    consumer_number: Mapped[str | None] = mapped_column(Text)
    tariff_category: Mapped[str | None] = mapped_column(Text)
    monthly_consumption_kwh: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    roof_type: Mapped[str | None] = mapped_column(Text)
    roof_area_m2: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    building_height_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[int | None] = mapped_column(Integer)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(Text)
    system_type: Mapped[str] = mapped_column(Text)
    country_code: Mapped[str | None] = mapped_column(Text)
    currency_code: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    target_capacity_kwp: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class ProjectRevision(Base):
    __tablename__ = "project_revisions"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    project_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    revision_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    design_data: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    assumptions: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    lock_version: Mapped[int] = mapped_column(Integer, server_default="1")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    release_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class CalculationRun(Base):
    """One engineering check, recorded whole. Append-only: a database trigger rejects changes."""

    __tablename__ = "calculation_runs"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    project_revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    calculation_type: Mapped[str] = mapped_column(Text)
    engine_version: Mapped[str] = mapped_column(Text)
    ruleset_id: Mapped[str] = mapped_column(Text)
    ruleset_version: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    request: Mapped[dict[str, Any]] = mapped_column(JSONB)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    output_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    findings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    assumptions: Mapped[list[str]] = mapped_column(JSONB)
    origin: Mapped[str] = mapped_column(Text, server_default="api")
    rerun_of: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("calculation_runs.id"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class BomHeader(Base):
    """A bill of materials for one project revision. Released BOMs are frozen by a database
    trigger; the only change allowed after release is released -> superseded."""

    __tablename__ = "bom_headers"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    project_revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    bom_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    currency_code: Mapped[str] = mapped_column(Text)
    region_code: Mapped[str | None] = mapped_column(Text)
    calculation_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(Text)
    lock_version: Mapped[int] = mapped_column(Integer, server_default="1")
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    released_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    supersedes_bom_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bom_headers.id"))
    totals: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BomLine(Base):
    __tablename__ = "bom_lines"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    bom_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    position: Mapped[int] = mapped_column(Integer)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    product_specification_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    category_code: Mapped[str] = mapped_column(Text)
    description_snapshot: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    unit_code: Mapped[str] = mapped_column(Text)
    hsn_code_snapshot: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(Text)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    price_source: Mapped[str | None] = mapped_column(Text)
    supplier_offer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("supplier_offers.id"))
    tsd_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("inventory_items.id"))
    manual_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    manual_currency_code: Mapped[str | None] = mapped_column(Text)
    manual_price_reference: Mapped[str | None] = mapped_column(Text)
    tax_rate_percent: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    fx_source: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)


class BomPriceSnapshot(Base):
    """The price of one BOM line frozen at release. Append-only (database trigger)."""

    __tablename__ = "bom_price_snapshots"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    bom_line_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    source_type: Mapped[str] = mapped_column(Text)
    supplier_offer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("supplier_offers.id"))
    source_reference: Mapped[str | None] = mapped_column(Text)
    currency_code: Mapped[str] = mapped_column(Text)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    tax_rate_percent: Mapped[Decimal | None] = mapped_column(Numeric(7, 4))
    tax_inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    fx_source: Mapped[str | None] = mapped_column(Text)
    price_valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    captured_at: Mapped[datetime] = _ts()


class Document(Base):
    """A generated file from a released BOM. Immutable once ready or failed (database trigger)."""

    __tablename__ = "documents"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    project_revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    bom_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    filename: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(Text)
    object_key: Mapped[str | None] = mapped_column(Text)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    branding: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrganizationBranding(Base):
    __tablename__ = "organization_branding"
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), primary_key=True
    )
    display_name: Mapped[str | None] = mapped_column(Text)
    primary_color: Mapped[str | None] = mapped_column(Text)
    accent_color: Mapped[str | None] = mapped_column(Text)
    contact_email: Mapped[str | None] = mapped_column(Text)
    contact_phone: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    logo_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stored_files.id"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _ts()


class PlatformAdmin(Base):
    """Service operator access; one active platform_owner is enforced by migration 0019."""

    __tablename__ = "platform_admins"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(Text)
    granted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = _ts()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Plan(Base):
    """Price and limits are frozen once a plan leaves draft (database trigger)."""

    __tablename__ = "plans"
    id: Mapped[uuid.UUID] = _pk()
    code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    currency_code: Mapped[str] = mapped_column(Text)
    price_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    billing_interval: Mapped[str] = mapped_column(Text)
    trial_days: Mapped[int] = mapped_column(Integer, server_default="0")
    max_members: Mapped[int | None] = mapped_column(Integer)
    max_active_projects: Mapped[int | None] = mapped_column(Integer)
    max_documents_per_month: Mapped[int | None] = mapped_column(Integer)
    is_default: Mapped[bool] = mapped_column(Boolean, server_default="false")
    sort_order: Mapped[int] = mapped_column(Integer, server_default="0")
    # 'none', 'basic' or 'advanced' (Phase 9). Not frozen: changeable on an active plan.
    accounting_tier: Mapped[str] = mapped_column(Text, server_default="basic")
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plans.id"))
    status: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(Text)
    provider_subscription_id: Mapped[str | None] = mapped_column(Text)
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, server_default="false")
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()
    lock_version: Mapped[int] = mapped_column(Integer, server_default="1")


class ProviderPlan(Base):
    """A payment provider's own plan id for one of our plans (Razorpay needs one per plan).
    Our plans are frozen once active, so the mapping never changes; rows are never edited."""

    __tablename__ = "provider_plans"
    id: Mapped[uuid.UUID] = _pk()
    provider: Mapped[str] = mapped_column(Text)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("plans.id"))
    provider_plan_id: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class PaymentEvent(Base):
    """A webhook as received. Stored before processing; outcome is recorded once."""

    __tablename__ = "payment_events"
    id: Mapped[uuid.UUID] = _pk()
    provider: Mapped[str] = mapped_column(Text)
    provider_event_id: Mapped[str] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    payload_sha256: Mapped[str] = mapped_column(Text)
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = _ts()
    outcome: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    subscription_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    provider: Mapped[str] = mapped_column(Text)
    provider_payment_id: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text, server_default="charge")
    status: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency_code: Mapped[str] = mapped_column(Text)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Warehouse(Base):
    __tablename__ = "warehouses"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    product_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("products.id"))
    sku: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    unit_code: Mapped[str] = mapped_column(Text)
    reorder_level: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # TSD source company only: shown to companies granted TSD stock, at this price (INR, pre-tax).
    shared: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    partner_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class TsdStockSettings(Base):
    """Single row: which company's stock is TSD stock."""

    __tablename__ = "tsd_stock_settings"
    id: Mapped[bool] = mapped_column(Boolean, primary_key=True, server_default=text("true"))
    source_organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _ts()


class TsdStockAccess(Base):
    """A company allowed to see TSD stock. Revoked, never deleted."""

    __tablename__ = "tsd_stock_access"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    note: Mapped[str | None] = mapped_column(Text)
    granted_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = _ts()
    revoked_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StockBalance(Base):
    """Written only by the stock movement trigger."""

    __tablename__ = "stock_balances"
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    on_hand: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    updated_at: Mapped[datetime] = _ts()


class StockMovement(Base):
    """Append-only ledger; balance_after is set by the database."""

    __tablename__ = "stock_movements"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    balance_after: Mapped[Decimal] = mapped_column(Numeric(14, 3), server_default=FetchedValue())
    unit_cost: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    currency_code: Mapped[str | None] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    transfer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    purchase_order_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class PurchaseRequest(Base):
    __tablename__ = "purchase_requests"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    needed_by: Mapped[date | None] = mapped_column(Date)
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id"))
    notes: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class PurchaseRequestLine(Base):
    __tablename__ = "purchase_request_lines"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    note: Mapped[str | None] = mapped_column(Text)


class QuoteRequest(Base):
    __tablename__ = "quote_requests"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("suppliers.id"))
    status: Mapped[str] = mapped_column(Text, server_default="requested")
    currency_code: Mapped[str | None] = mapped_column(Text)
    valid_until: Mapped[date | None] = mapped_column(Date)
    supplier_reference: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class QuoteLine(Base):
    __tablename__ = "quote_lines"
    quote_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("quote_requests.id"), primary_key=True)
    request_line_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("purchase_request_lines.id"), primary_key=True
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)


class PurchaseOrder(Base):
    """status moves between issued, partially_received and received only by stock receipts."""

    __tablename__ = "purchase_orders"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[int] = mapped_column(Integer)
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("suppliers.id"))
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    request_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    quote_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    currency_code: Mapped[str] = mapped_column(Text)
    expected_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    close_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class PurchaseOrderLine(Base):
    """received_quantity is written by the database when receipts are posted or reversed."""

    __tablename__ = "purchase_order_lines"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    received_quantity: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), server_default=FetchedValue()
    )
    request_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


# ---------------------------------------------------------------- marketplace (ADR-0004)
class SupplierProfile(Base):
    """A marketplace supplier's legal details and the platform owner's approval."""

    __tablename__ = "supplier_profiles"
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), primary_key=True
    )
    legal_name: Mapped[str] = mapped_column(Text)
    gstin: Mapped[str] = mapped_column(Text)
    contact_email: Mapped[str] = mapped_column(CITEXT)
    contact_phone: Mapped[str] = mapped_column(Text)
    address: Mapped[str] = mapped_column(Text)
    about: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="pending")
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Razorpay Route linked account (acc_...) the supplier is paid to. Bank details stay there.
    payout_account_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class MarketSettings(Base):
    """Single row. Rates in basis points: 300 = 3 %."""

    __tablename__ = "market_settings"
    id: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    commission_bps: Mapped[int] = mapped_column(Integer)
    fee_gst_bps: Mapped[int] = mapped_column(Integer)
    gst_tcs_bps: Mapped[int] = mapped_column(Integer)
    income_tax_tds_bps: Mapped[int] = mapped_column(Integer)
    auto_release_days: Mapped[int] = mapped_column(Integer)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _ts()


class MarketListing(Base):
    """A supplier's own price (INR, before GST). Companies never see this number."""

    __tablename__ = "market_listings"
    id: Mapped[uuid.UUID] = _pk()
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    gst_rate_bps: Mapped[int] = mapped_column(Integer)
    min_order_qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), server_default="1")
    stock_qty: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class MarketRfq(Base):
    __tablename__ = "market_rfqs"
    id: Mapped[uuid.UUID] = _pk()
    number: Mapped[int] = mapped_column(Integer, server_default=FetchedValue())
    buyer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    title: Mapped[str] = mapped_column(Text)
    delivery_location: Mapped[str] = mapped_column(Text)
    needed_by: Mapped[date | None] = mapped_column(Date)
    closes_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="open")
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class MarketRfqLine(Base):
    __tablename__ = "market_rfq_lines"
    id: Mapped[uuid.UUID] = _pk()
    rfq_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("market_rfqs.id"))
    line_no: Mapped[int] = mapped_column(Integer)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    note: Mapped[str | None] = mapped_column(Text)


class MarketRfqInvite(Base):
    __tablename__ = "market_rfq_invites"
    rfq_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("market_rfqs.id"), primary_key=True)
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    invited_at: Mapped[datetime] = _ts()


class MarketProposal(Base):
    """One supplier's private answer to one RFQ. Other suppliers never see it."""

    __tablename__ = "market_proposals"
    id: Mapped[uuid.UUID] = _pk()
    rfq_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("market_rfqs.id"))
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    status: Mapped[str] = mapped_column(Text, server_default="submitted")
    valid_until: Mapped[date] = mapped_column(Date)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)
    submitted_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class MarketProposalLine(Base):
    __tablename__ = "market_proposal_lines"
    proposal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("market_proposals.id"), primary_key=True
    )
    rfq_line_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("market_rfq_lines.id"), primary_key=True
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    gst_rate_bps: Mapped[int] = mapped_column(Integer)


class MarketOrder(Base):
    """Parties and amounts are fixed at creation (database trigger); totals are CHECKed.

    Buyer sees goods_amount + fee_amount as one subtotal; the supplier sees goods and payout;
    only the platform owner sees every column."""

    __tablename__ = "market_orders"
    id: Mapped[uuid.UUID] = _pk()
    number: Mapped[int] = mapped_column(Integer, server_default=FetchedValue())
    buyer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    proposal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("market_proposals.id"))
    status: Mapped[str] = mapped_column(Text, server_default="awaiting_payment")
    currency_code: Mapped[str] = mapped_column(Text, server_default="INR")
    delivery_address: Mapped[str] = mapped_column(Text)
    contact_name: Mapped[str] = mapped_column(Text)
    contact_phone: Mapped[str] = mapped_column(Text)
    buyer_note: Mapped[str | None] = mapped_column(Text)
    commission_bps: Mapped[int] = mapped_column(Integer)
    fee_gst_bps: Mapped[int] = mapped_column(Integer)
    gst_tcs_bps: Mapped[int] = mapped_column(Integer)
    income_tax_tds_bps: Mapped[int] = mapped_column(Integer)
    goods_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    goods_gst: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    fee_gst: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    tcs_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    tds_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    payout_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    provider: Mapped[str] = mapped_column(Text)
    payment_link_id: Mapped[str | None] = mapped_column(Text)
    payment_url: Mapped[str | None] = mapped_column(Text)
    payment_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payment_id: Mapped[str | None] = mapped_column(Text)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shipment_note: Mapped[str | None] = mapped_column(Text)
    dispute_note: Mapped[str | None] = mapped_column(Text)
    disputed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transfer_id: Mapped[str | None] = mapped_column(Text)
    settle_error: Mapped[str | None] = mapped_column(Text)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refund_id: Mapped[str | None] = mapped_column(Text)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class MarketOrderLine(Base):
    """Never changes (database trigger)."""

    __tablename__ = "market_order_lines"
    id: Mapped[uuid.UUID] = _pk()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("market_orders.id"))
    line_no: Mapped[int] = mapped_column(Integer)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    description: Mapped[str] = mapped_column(Text)
    hsn_code: Mapped[str | None] = mapped_column(Text)
    listing_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("market_listings.id"))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    gst_rate_bps: Mapped[int] = mapped_column(Integer)
    goods_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    goods_gst: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))


class MarketPaymentEvent(Base):
    __tablename__ = "market_payment_events"
    id: Mapped[uuid.UUID] = _pk()
    provider: Mapped[str] = mapped_column(Text)
    provider_event_id: Mapped[str] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text)
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("market_orders.id"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    payload_sha256: Mapped[str] = mapped_column(Text)
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = _ts()
    outcome: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Lead(Base):
    """An enquiry, from first contact until it is won or lost (migration 0023)."""

    __tablename__ = "leads"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    company: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(CITEXT)
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    postal_code: Mapped[str | None] = mapped_column(Text)
    customer_type: Mapped[str] = mapped_column(Text, server_default="residential")
    source: Mapped[str] = mapped_column(Text, server_default="other")
    source_detail: Mapped[str | None] = mapped_column(Text)
    system_type: Mapped[str | None] = mapped_column(Text)
    capacity_kwp: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    monthly_bill: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    monthly_consumption_kwh: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    roof_type: Mapped[str | None] = mapped_column(Text)
    estimated_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    requirement: Mapped[str | None] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text, server_default="new")
    priority: Mapped[str] = mapped_column(Text, server_default="warm")
    lost_reason: Mapped[str | None] = mapped_column(Text)
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    next_follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_ip: Mapped[str | None] = mapped_column(INET)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class LeadActivity(Base):
    """One entry in a lead's history. Append-only (trigger)."""

    __tablename__ = "lead_activities"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    lead_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class LeadCapture(Base):
    """An organization's public enquiry form. form_key is public (it is in the link)."""

    __tablename__ = "lead_capture"
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), primary_key=True
    )
    form_key: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    intro: Mapped[str | None] = mapped_column(Text)
    assign_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


# ---------------------------------------------------------------- accounting (Phase 9)
class AccountingSettings(Base):
    __tablename__ = "accounting_settings"
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), primary_key=True
    )
    legal_name: Mapped[str] = mapped_column(Text)
    gstin: Mapped[str | None] = mapped_column(Text)
    gst_state_code: Mapped[str] = mapped_column(Text)
    pan: Mapped[str | None] = mapped_column(Text)
    gst_registration: Mapped[str] = mapped_column(Text, server_default="regular")
    base_currency: Mapped[str] = mapped_column(Text, server_default="INR")
    books_start: Mapped[date] = mapped_column(Date)
    lock_date: Mapped[date | None] = mapped_column(Date)
    gst_filing: Mapped[str | None] = mapped_column(Text)
    composition_rate: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    group_name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text, server_default="general")
    system_key: Mapped[str | None] = mapped_column(Text)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class JournalEntry(Base):
    """Append-only; balanced at commit (deferred database triggers)."""

    __tablename__ = "journal_entries"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[str] = mapped_column(Text)
    entry_date: Mapped[date] = mapped_column(Date)
    narration: Mapped[str | None] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text)
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class JournalLine(Base):
    __tablename__ = "journal_lines"
    id: Mapped[uuid.UUID] = _pk()
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    line_no: Mapped[int] = mapped_column(Integer)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    debit: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    credit: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    description: Mapped[str | None] = mapped_column(Text)
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class AccountingSequence(Base):
    __tablename__ = "accounting_sequences"
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), primary_key=True
    )
    series: Mapped[str] = mapped_column(Text, primary_key=True)
    fiscal_year: Mapped[str] = mapped_column(Text, primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer, server_default="1")


class SalesInvoice(Base):
    """Drafts are editable; issued invoices are frozen (database trigger) until cancelled."""

    __tablename__ = "sales_invoices"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="draft")
    kind: Mapped[str] = mapped_column(Text, server_default="tax_invoice")
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    bom_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    invoice_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    place_of_supply: Mapped[str] = mapped_column(Text)
    supply_type: Mapped[str] = mapped_column(Text)
    customer_name: Mapped[str] = mapped_column(Text)
    customer_gstin: Mapped[str | None] = mapped_column(Text)
    billing_address: Mapped[str | None] = mapped_column(Text)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    round_off: Mapped[Decimal] = mapped_column(Numeric(6, 2), server_default="0")
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    notes: Mapped[str | None] = mapped_column(Text)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancel_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    currency_code: Mapped[str] = mapped_column(Text, server_default="INR")
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))
    foreign_total: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    export_lut: Mapped[str | None] = mapped_column(Text)
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class SalesInvoiceLine(Base):
    __tablename__ = "sales_invoice_lines"
    id: Mapped[uuid.UUID] = _pk()
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    hsn_sac: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    unit_code: Mapped[str] = mapped_column(Text)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    discount_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default="0")
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    foreign_unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class SupplierBill(Base):
    __tablename__ = "supplier_bills"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="posted")
    supplier_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("suppliers.id"))
    supplier_name: Mapped[str] = mapped_column(Text)
    supplier_gstin: Mapped[str | None] = mapped_column(Text)
    supplier_invoice_number: Mapped[str] = mapped_column(Text)
    bill_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    purchase_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    supply_type: Mapped[str] = mapped_column(Text)
    itc_claimed: Mapped[bool] = mapped_column(Boolean)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    round_off: Mapped[Decimal] = mapped_column(Numeric(6, 2), server_default="0")
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    cancel_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class SupplierBillLine(Base):
    __tablename__ = "supplier_bill_lines"
    id: Mapped[uuid.UUID] = _pk()
    bill_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    hsn_sac: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class Expense(Base):
    __tablename__ = "expenses"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="posted")
    expense_date: Mapped[date] = mapped_column(Date)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    paid_from_account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    vendor_name: Mapped[str | None] = mapped_column(Text)
    vendor_gstin: Mapped[str | None] = mapped_column(Text)
    vendor_invoice_number: Mapped[str | None] = mapped_column(Text)
    hsn_sac: Mapped[str | None] = mapped_column(Text)
    supply_type: Mapped[str] = mapped_column(Text)
    itc_claimed: Mapped[bool] = mapped_column(Boolean)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), server_default="0")
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    attachment_file_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(Text)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    cancel_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class Settlement(Base):
    """A receipt from a customer (direction 'in') or a payment to a supplier ('out')."""

    __tablename__ = "settlements"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[str] = mapped_column(Text)
    direction: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="posted")
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("suppliers.id"))
    settle_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    mode: Mapped[str] = mapped_column(Text)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reference: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    currency_code: Mapped[str] = mapped_column(Text, server_default="INR")
    foreign_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))
    fx_difference: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    cancel_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class SettlementAllocation(Base):
    __tablename__ = "settlement_allocations"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    settlement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    bill_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    created_at: Mapped[datetime] = _ts()


class AdjustmentNote(Base):
    """Credit note to a customer (kind 'credit', against an invoice) or debit note to a
    supplier (kind 'debit', against a bill). Posted when recorded; cancelled by reversal."""

    __tablename__ = "adjustment_notes"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    number: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="posted")
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    bill_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    party_name: Mapped[str] = mapped_column(Text)
    note_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(Text)
    supply_type: Mapped[str] = mapped_column(Text)
    gst_adjusted: Mapped[bool] = mapped_column(Boolean)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    applied: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(Text)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    cancel_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class AdjustmentNoteLine(Base):
    __tablename__ = "adjustment_note_lines"
    id: Mapped[uuid.UUID] = _pk()
    note_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    hsn_sac: Mapped[str | None] = mapped_column(Text)
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class FiscalYearClose(Base):
    __tablename__ = "fiscal_year_closes"
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), primary_key=True
    )
    fiscal_year: Mapped[str] = mapped_column(Text, primary_key=True)
    period_end: Mapped[date] = mapped_column(Date)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    profit: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class GstReturn(Base):
    __tablename__ = "gst_returns"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    return_type: Mapped[str] = mapped_column(Text)
    period: Mapped[str] = mapped_column(Text)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, server_default="filed")
    arn: Mapped[str | None] = mapped_column(Text)
    filed_on: Mapped[date] = mapped_column(Date)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB)
    filed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class Gstr2bDocument(Base):
    __tablename__ = "gstr2b_documents"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    period: Mapped[str] = mapped_column(Text)
    supplier_gstin: Mapped[str] = mapped_column(Text)
    supplier_name: Mapped[str | None] = mapped_column(Text)
    doc_type: Mapped[str] = mapped_column(Text)
    doc_number: Mapped[str] = mapped_column(Text)
    doc_date: Mapped[date] = mapped_column(Date)
    taxable: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    igst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    cgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    sgst: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    itc_available: Mapped[bool] = mapped_column(Boolean)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, server_default="false")
    bill_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ims_action: Mapped[str] = mapped_column(Text, server_default="pending")
    ims_reason: Mapped[str | None] = mapped_column(Text)
    imported_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class PlatformBooks(Base):
    """Single row: the company whose books hold the platform owner's accounts."""

    __tablename__ = "platform_books"
    id: Mapped[bool] = mapped_column(Boolean, primary_key=True, server_default=text("true"))
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    sac_code: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = _ts()


class PlatformPaymentPosting(Base):
    __tablename__ = "platform_payment_postings"
    payment_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("payments.id"), primary_key=True)
    books_organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    status: Mapped[str] = mapped_column(Text)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    settlement_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, server_default="1")
    updated_at: Mapped[datetime] = _ts()


class PlatformRevenueSchedule(Base):
    __tablename__ = "platform_revenue_schedules"
    invoice_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    service_start: Mapped[date] = mapped_column(Date)
    service_end: Mapped[date] = mapped_column(Date)
    recognised: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    recognised_through: Mapped[date | None] = mapped_column(Date)


class PlatformCustomer(Base):
    """The customer record, in the platform's books, for a company that pays the platform."""

    __tablename__ = "platform_customers"
    tenant_organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id"), primary_key=True
    )
    books_organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id"))


class FixedAsset(Base):
    __tablename__ = "fixed_assets"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    put_to_use: Mapped[date] = mapped_column(Date)
    cost: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    salvage: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    method: Mapped[str] = mapped_column(Text)
    rate: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    opening_depreciation: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    depreciated: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    depreciated_through: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, server_default="active")
    disposed_on: Mapped[date | None] = mapped_column(Date)
    disposal_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    disposal_journal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class DepreciationRun(Base):
    __tablename__ = "depreciation_runs"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    through: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reversal_journal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class DepreciationLine(Base):
    __tablename__ = "depreciation_lines"
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    asset_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    date_from: Mapped[date] = mapped_column(Date)
    date_to: Mapped[date] = mapped_column(Date)
    prev_through: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))


class BankStatementImport(Base):
    __tablename__ = "bank_statement_imports"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    filename: Mapped[str | None] = mapped_column(Text)
    added: Mapped[int] = mapped_column(Integer)
    skipped: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class BankStatementLine(Base):
    __tablename__ = "bank_statement_lines"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    import_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    txn_date: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    balance: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    fingerprint: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="unmatched")
    journal_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    matched_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()


class TdsChallan(Base):
    __tablename__ = "tds_challans"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    period: Mapped[str] = mapped_column(Text)
    paid_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    interest: Mapped[Decimal] = mapped_column(Numeric(18, 2), server_default="0")
    challan_number: Mapped[str] = mapped_column(Text)
    bsr_code: Mapped[str] = mapped_column(Text)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()


class TdsEntry(Base):
    __tablename__ = "tds_entries"
    id: Mapped[uuid.UUID] = _pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id"))
    direction: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="posted")
    settlement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("settlements.id"))
    section: Mapped[str] = mapped_column(Text)
    act_reference: Mapped[str] = mapped_column(Text)
    payment_code: Mapped[str | None] = mapped_column(Text)
    party_name: Mapped[str] = mapped_column(Text)
    pan: Mapped[str | None] = mapped_column(Text)
    entry_date: Mapped[date] = mapped_column(Date)
    base_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    certificate: Mapped[str | None] = mapped_column(Text)
    challan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = _ts()
