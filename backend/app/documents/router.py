"""Generated documents and company branding.

A document is made from a released BOM only, so its content comes from frozen records. Small files
are rendered in the request (the "small files" path of the plan); `render_document` is the same
function the `tsdc-export` Cloud Run Job will call for large batches. Files go to the private
bucket under a new key every time and are downloaded through short-lived signed URLs.
"""

import hashlib
import logging
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.billing import entitlements
from app.boms.router import _get_bom
from app.crm.projects import WriterDep, _get_project, code
from app.db.models import (
    BomHeader,
    Document,
    OrganizationBranding,
    Project,
    ProjectRevision,
    StoredFile,
    User,
)
from app.documents import render
from app.documents.data import brand_for, gather
from app.storage.blobstore import BlobStore
from app.storage.policy import clean_filename
from app.storage.router import BlobStoreDep
from app.tenancy.context import ManagerDep, TenantContext, TenantDep

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["documents"])

Kind = Literal["proposal_pdf", "bom_pdf", "bom_xlsx"]
PDF = "application/pdf"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORMATS: dict[str, tuple[str, str, str]] = {
    "proposal_pdf": ("Proposal", "pdf", PDF),
    "bom_pdf": ("BOM", "pdf", PDF),
    "bom_xlsx": ("BOM", "xlsx", XLSX),
}


class DocumentIn(StrictIn):
    kind: Kind


class DocumentOut(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    filename: str
    content_type: str
    size_bytes: int | None
    sha256: str | None
    error: str | None
    revision_number: int
    bom_id: uuid.UUID
    bom_number: int
    created_by_name: str | None
    created_at: datetime
    completed_at: datetime | None


class DownloadOut(BaseModel):
    url: str
    filename: str


def _out(doc: Document, n: int, bom_number: int, who: str | None) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        kind=doc.kind,
        status=doc.status,
        filename=doc.filename,
        content_type=doc.content_type,
        size_bytes=doc.size_bytes,
        sha256=doc.sha256,
        error=doc.error,
        revision_number=n,
        bom_id=doc.bom_id,
        bom_number=bom_number,
        created_by_name=who,
        created_at=doc.created_at,
        completed_at=doc.completed_at,
    )


def _logo(db: Session, store: BlobStore, org_id: uuid.UUID) -> bytes | None:
    b = db.get(OrganizationBranding, org_id)
    if b is None or b.logo_file_id is None:
        return None
    f = db.get(StoredFile, b.logo_file_id)
    if f is None or f.status != "ready":
        return None
    return store.read_all(f.object_key)


def render_document(
    db: Session, store: BlobStore, doc: Document, bom: BomHeader, r: ProjectRevision
) -> None:
    """Render, store and mark ready (or failed). The row is updated exactly once."""
    try:
        brand = brand_for(db, doc.organization_id, _logo(db, store, doc.organization_id))
        data = gather(db, doc.id, bom, r, brand)
        content = {
            "proposal_pdf": render.proposal_pdf,
            "bom_pdf": render.bom_pdf,
            "bom_xlsx": render.bom_xlsx,
        }[doc.kind](data)
        key = f"org/{doc.organization_id}/documents/{doc.id}"
        store.write(key, content, doc.content_type)
        doc.object_key = key
        doc.size_bytes = len(content)
        doc.sha256 = hashlib.sha256(content).hexdigest()
        doc.branding = brand.snapshot()
        doc.status = "ready"
    except Exception as exc:  # noqa: BLE001 - recorded on the document, never half-written
        log.exception("document render failed", extra={"document_id": str(doc.id)})
        doc.status = "failed"
        doc.error = type(exc).__name__
    doc.completed_at = datetime.now(UTC)
    db.flush()


@router.post("/projects/{project_id}/boms/{bom_id}/documents", status_code=status.HTTP_201_CREATED)
def create_document(
    project_id: uuid.UUID,
    bom_id: uuid.UUID,
    body: DocumentIn,
    tenant: WriterDep,
    db: DbDep,
    store: BlobStoreDep,
) -> DocumentOut:
    p = _get_project(db, tenant, project_id)
    bom, r = _get_bom(db, tenant, p, bom_id)
    if bom.status == "draft":
        raise AppError(409, "bom_not_released", "Release the BOM before making documents")
    entitlements.check(db, tenant.organization_id, "documents_per_month")
    label, ext, ctype = FORMATS[body.kind]
    filename = clean_filename(
        f"{code(p.number)}-R{r.revision_number}-{label}-{bom.bom_number}.{ext}"
    )
    doc = Document(
        id=uuid.uuid4(),
        organization_id=tenant.organization_id,
        project_revision_id=r.id,
        bom_id=bom.id,
        kind=body.kind,
        filename=filename,
        content_type=ctype,
        created_by=tenant.user_id,
    )
    db.add(doc)
    db.flush()
    render_document(db, store, doc, bom, r)
    record(
        db,
        action="document.generated",
        resource_type="document",
        resource_id=doc.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"kind": body.kind, "status": doc.status, "bom_id": str(bom.id)},
    )
    db.commit()
    who = db.scalar(select(User.full_name).where(User.id == tenant.user_id))
    return _out(doc, r.revision_number, bom.bom_number, who)


def _doc_query(t: TenantContext, p: Project):  # type: ignore[no-untyped-def]
    return (
        select(Document, ProjectRevision.revision_number, BomHeader.bom_number, User.full_name)
        .join(ProjectRevision, ProjectRevision.id == Document.project_revision_id)
        .join(BomHeader, BomHeader.id == Document.bom_id)
        .outerjoin(User, User.id == Document.created_by)
        .where(Document.organization_id == t.organization_id, ProjectRevision.project_id == p.id)
    )


@router.get("/projects/{project_id}/documents")
def list_documents(project_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> list[DocumentOut]:
    p = _get_project(db, tenant, project_id)
    rows = db.execute(_doc_query(tenant, p).order_by(Document.created_at.desc()).limit(100))
    return [_out(d, n, b, w) for d, n, b, w in rows]


@router.get("/projects/{project_id}/documents/{document_id}/download")
def download_document(
    project_id: uuid.UUID,
    document_id: uuid.UUID,
    tenant: TenantDep,
    db: DbDep,
    store: BlobStoreDep,
) -> DownloadOut:
    p = _get_project(db, tenant, project_id)
    row = db.execute(_doc_query(tenant, p).where(Document.id == document_id)).first()
    if row is None:
        raise AppError(404, "not_found", "Document not found")
    doc = row[0]
    if doc.status != "ready" or doc.object_key is None:
        raise AppError(409, "document_not_ready", "This document was not created")
    return DownloadOut(
        url=store.presign_download(doc.object_key, doc.filename, doc.content_type),
        filename=doc.filename,
    )


# ---------------------------------------------------------------- branding
Color = str


class BrandingIn(StrictIn):
    display_name: str | None = Field(default=None, max_length=120)
    primary_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    accent_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    contact_email: str | None = Field(default=None, max_length=200)
    contact_phone: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=400)
    logo_file_id: uuid.UUID | None = None


class BrandingOut(BaseModel):
    display_name: str | None
    primary_color: str | None
    accent_color: str | None
    contact_email: str | None
    contact_phone: str | None
    address: str | None
    logo_file_id: uuid.UUID | None
    logo_url: str | None
    updated_at: datetime | None


def _branding_out(b: OrganizationBranding | None, logo_url: str | None) -> BrandingOut:
    return BrandingOut(
        display_name=b.display_name if b else None,
        primary_color=b.primary_color if b else None,
        accent_color=b.accent_color if b else None,
        contact_email=b.contact_email if b else None,
        contact_phone=b.contact_phone if b else None,
        address=b.address if b else None,
        logo_file_id=b.logo_file_id if b else None,
        logo_url=logo_url,
        updated_at=b.updated_at if b else None,
    )


def _logo_url(db: Session, store: BlobStore, b: OrganizationBranding | None) -> str | None:
    if b is None or b.logo_file_id is None:
        return None
    f = db.get(StoredFile, b.logo_file_id)
    if f is None or f.status != "ready":
        return None
    return store.presign_download(f.object_key, f.original_filename, f.content_type)


@router.get("/organization/branding")
def get_branding(tenant: TenantDep, db: DbDep, store: BlobStoreDep) -> BrandingOut:
    b = db.get(OrganizationBranding, tenant.organization_id)
    return _branding_out(b, _logo_url(db, store, b))


@router.put("/organization/branding")
def put_branding(
    body: BrandingIn, tenant: ManagerDep, db: DbDep, store: BlobStoreDep
) -> BrandingOut:
    if body.logo_file_id is not None:
        f = db.get(StoredFile, body.logo_file_id)
        if (
            f is None
            or f.organization_id != tenant.organization_id
            or f.purpose != "branding_logo"
            or f.status != "ready"
        ):
            raise AppError(422, "invalid_logo", "Upload the logo as a PNG or JPEG image first")
    b = db.get(OrganizationBranding, tenant.organization_id)
    if b is None:
        b = OrganizationBranding(organization_id=tenant.organization_id)
        db.add(b)
    for f_name in BrandingIn.model_fields:
        value = getattr(body, f_name)
        setattr(b, f_name, value.strip() or None if isinstance(value, str) else value)
    b.updated_by = tenant.user_id
    b.updated_at = datetime.now(UTC)
    record(
        db,
        action="branding.updated",
        resource_type="organization",
        resource_id=tenant.organization_id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"logo": body.logo_file_id is not None},
    )
    db.commit()
    return _branding_out(b, _logo_url(db, store, b))
