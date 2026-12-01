"""Bills of materials for project revisions. Writers build, edit and release; anyone can read."""

import uuid
from typing import Any

from fastapi import APIRouter, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import DbDep
from app.boms import service as svc
from app.boms.schemas import (
    BomCreateIn,
    BomOut,
    BomPatchIn,
    BomSummary,
    LineIn,
    LineOut,
    LinePatchIn,
    OfferOption,
    ReleaseIn,
    TaxAllIn,
)
from app.crm.projects import WriterDep, _get_project, _get_revision
from app.db.models import BomHeader, BomLine, Project, ProjectRevision, SupplierOffer, User
from app.jnm import service as jnm_stock
from app.tenancy.context import TenantContext, TenantDep

router = APIRouter(prefix="/api/v1/projects", tags=["boms"])


def _audit(db: Session, t: TenantContext, action: str, bom: BomHeader, **meta: Any) -> None:
    record(
        db,
        action=action,
        resource_type="bom",
        resource_id=bom.id,
        organization_id=t.organization_id,
        actor_user_id=t.user_id,
        metadata=meta,
    )


def _get_bom(
    db: Session, t: TenantContext, p: Project, bom_id: uuid.UUID, *, lock: bool = False
) -> tuple[BomHeader, ProjectRevision]:
    stmt = (
        select(BomHeader, ProjectRevision)
        .join(
            ProjectRevision,
            (ProjectRevision.id == BomHeader.project_revision_id)
            & (ProjectRevision.organization_id == BomHeader.organization_id),
        )
        .where(
            BomHeader.id == bom_id,
            BomHeader.organization_id == t.organization_id,
            ProjectRevision.project_id == p.id,
        )
    )
    if lock:
        stmt = stmt.with_for_update(of=BomHeader)
    row = db.execute(stmt).first()
    if row is None:
        raise AppError(404, "not_found", "BOM not found")
    return row[0], row[1]


def _editable(bom: BomHeader, lock_version: int) -> None:
    if bom.status != "draft":
        raise AppError(
            409, "bom_locked", "A released BOM cannot change. Make a new version to edit it."
        )
    if bom.lock_version != lock_version:
        raise AppError(
            409, "bom_conflict", "Someone else changed this BOM. Reload to see their changes."
        )


def _touch(bom: BomHeader) -> None:
    bom.lock_version += 1
    bom.updated_at = svc.now()


def _name(db: Session, uid: uuid.UUID | None) -> str | None:
    return db.scalar(select(User.full_name).where(User.id == uid)) if uid else None


def _out(db: Session, bom: BomHeader, r: ProjectRevision) -> BomOut:
    views = svc.load_lines(db, bom)
    lines = [
        LineOut(
            id=v.line.id,
            position=v.line.position,
            product_id=v.line.product_id,
            spec_version_id=v.line.product_specification_version_id,
            spec_version_number=v.version_number,
            spec_version_status=v.version_status,
            category_code=v.line.category_code,
            description=v.line.description_snapshot,
            quantity=v.line.quantity,
            unit_code=v.line.unit_code,
            hsn_code=v.line.hsn_code_snapshot,
            origin=v.line.origin,
            provenance=v.line.provenance,
            price_source=v.line.price_source,
            supplier_offer_id=v.line.supplier_offer_id,
            jnm_item_id=v.line.jnm_item_id,
            manual_unit_price=v.line.manual_unit_price,
            manual_currency_code=v.line.manual_currency_code,
            manual_price_reference=v.line.manual_price_reference,
            tax_rate_percent=v.line.tax_rate_percent,
            fx_rate=v.line.fx_rate,
            fx_source=v.line.fx_source,
            notes=v.line.notes,
            quoted=svc.quoted(v),
            price=svc.line_price(bom, v),
        )
        for v in views
    ]
    return BomOut(
        id=bom.id,
        project_id=r.project_id,
        revision_number=r.revision_number,
        bom_number=bom.bom_number,
        status=bom.status,
        editable=bom.status == "draft",
        currency_code=bom.currency_code,
        region_code=bom.region_code,
        notes=bom.notes,
        lock_version=bom.lock_version,
        calculation_run_id=bom.calculation_run_id,
        supersedes_bom_id=bom.supersedes_bom_id,
        created_by_name=_name(db, bom.created_by),
        released_by_name=_name(db, bom.released_by),
        created_at=bom.created_at,
        released_at=bom.released_at,
        lines=lines,
        totals=svc.totals(bom, views),
        issues=svc.issues(db, bom, r, views),
    )


def _get_line(db: Session, bom: BomHeader, line_id: uuid.UUID) -> BomLine:
    ln = db.scalar(
        select(BomLine).where(
            BomLine.id == line_id,
            BomLine.bom_id == bom.id,
            BomLine.organization_id == bom.organization_id,
        )
    )
    if ln is None:
        raise AppError(404, "not_found", "BOM line not found")
    return ln


# ---------------------------------------------------------------- BOMs
@router.post("/{project_id}/revisions/{number}/boms", status_code=status.HTTP_201_CREATED)
def create_bom(
    project_id: uuid.UUID, number: int, body: BomCreateIn, tenant: WriterDep, db: DbDep
) -> BomOut:
    p = _get_project(db, tenant, project_id)
    r = _get_revision(db, p, number)
    bom = svc.generate(
        db,
        tenant.organization_id,
        p,
        r,
        body.currency_code,
        body.region_code,
        body.notes,
        tenant.user_id,
    )
    _audit(db, tenant, "bom.created", bom, project_id=str(p.id), revision=number)
    db.commit()
    db.refresh(bom)
    return _out(db, bom, r)


@router.get("/{project_id}/boms")
def list_boms(project_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> list[BomSummary]:
    p = _get_project(db, tenant, project_id)
    count = (
        select(func.count())
        .where(BomLine.bom_id == BomHeader.id)
        .correlate(BomHeader)
        .scalar_subquery()
    )
    rows = db.execute(
        select(BomHeader, ProjectRevision.revision_number, count)
        .join(
            ProjectRevision,
            (ProjectRevision.id == BomHeader.project_revision_id)
            & (ProjectRevision.organization_id == BomHeader.organization_id),
        )
        .where(
            ProjectRevision.project_id == p.id, BomHeader.organization_id == tenant.organization_id
        )
        .order_by(ProjectRevision.revision_number.desc(), BomHeader.bom_number.desc())
    ).all()
    return [
        BomSummary(
            id=b.id,
            revision_number=n,
            bom_number=b.bom_number,
            status=b.status,
            currency_code=b.currency_code,
            lines=c,
            gross=b.totals.get("gross"),
            created_at=b.created_at,
            released_at=b.released_at,
        )
        for b, n, c in rows
    ]


@router.get("/{project_id}/boms/{bom_id}")
def get_bom(project_id: uuid.UUID, bom_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> BomOut:
    p = _get_project(db, tenant, project_id)
    bom, r = _get_bom(db, tenant, p, bom_id)
    return _out(db, bom, r)


@router.patch("/{project_id}/boms/{bom_id}")
def update_bom(
    project_id: uuid.UUID, bom_id: uuid.UUID, body: BomPatchIn, tenant: WriterDep, db: DbDep
) -> BomOut:
    p = _get_project(db, tenant, project_id)
    bom, r = _get_bom(db, tenant, p, bom_id, lock=True)
    _editable(bom, body.lock_version)
    for f in body.model_fields_set - {"lock_version"}:
        setattr(bom, f, getattr(body, f))
    _touch(bom)
    db.commit()
    return _out(db, bom, r)


@router.delete("/{project_id}/boms/{bom_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bom(
    project_id: uuid.UUID,
    bom_id: uuid.UUID,
    tenant: WriterDep,
    db: DbDep,
    lock_version: int = Query(),
) -> None:
    p = _get_project(db, tenant, project_id)
    bom, _ = _get_bom(db, tenant, p, bom_id, lock=True)
    _editable(bom, lock_version)
    for ln in db.scalars(select(BomLine).where(BomLine.bom_id == bom.id)):
        db.delete(ln)
    db.flush()
    db.delete(bom)
    db.commit()


@router.post("/{project_id}/boms/{bom_id}/copy", status_code=status.HTTP_201_CREATED)
def copy_bom(project_id: uuid.UUID, bom_id: uuid.UUID, tenant: WriterDep, db: DbDep) -> BomOut:
    """A new draft from a released BOM: the way to change one."""
    p = _get_project(db, tenant, project_id)
    old, r = _get_bom(db, tenant, p, bom_id)
    if old.status == "draft":
        raise AppError(409, "bom_is_draft", "Edit the draft directly")
    lines = [v.line for v in svc.load_lines(db, old)]
    bom = svc.copy_bom(db, old, lines, tenant.user_id)
    _audit(db, tenant, "bom.created", bom, project_id=str(p.id), copied_from=str(old.id))
    db.commit()
    db.refresh(bom)
    return _out(db, bom, r)


@router.post("/{project_id}/boms/{bom_id}/release")
def release_bom(
    project_id: uuid.UUID, bom_id: uuid.UUID, body: ReleaseIn, tenant: WriterDep, db: DbDep
) -> BomOut:
    p = _get_project(db, tenant, project_id)
    bom, r = _get_bom(db, tenant, p, bom_id, lock=True)
    _editable(bom, body.lock_version)
    svc.release(db, bom, r, svc.load_lines(db, bom), tenant.user_id)
    _audit(
        db,
        tenant,
        "bom.released",
        bom,
        project_id=str(p.id),
        revision=r.revision_number,
        bom_number=bom.bom_number,
        gross=str(bom.totals.get("gross")),
    )
    db.commit()
    return _out(db, bom, r)


# ---------------------------------------------------------------- lines
@router.post("/{project_id}/boms/{bom_id}/lines", status_code=status.HTTP_201_CREATED)
def add_line(
    project_id: uuid.UUID, bom_id: uuid.UUID, body: LineIn, tenant: WriterDep, db: DbDep
) -> BomOut:
    p = _get_project(db, tenant, project_id)
    bom, r = _get_bom(db, tenant, p, bom_id, lock=True)
    _editable(bom, body.lock_version)
    s = svc.approved_row(db, tenant.organization_id, body.product_id, body.spec_version_id)
    pos = (db.scalar(select(func.max(BomLine.position)).where(BomLine.bom_id == bom.id)) or 0) + 1
    ln = svc.new_line(bom, s, pos, body.quantity, body.unit_code, "manual", {"source": "manual"})
    ln.notes = body.notes
    svc.pick_offer(db, bom, ln, svc.now())
    db.add(ln)
    _touch(bom)
    _audit(db, tenant, "bom.line_added", bom, product_id=str(body.product_id))
    db.commit()
    return _out(db, bom, r)


@router.patch("/{project_id}/boms/{bom_id}/lines/{line_id}")
def update_line(
    project_id: uuid.UUID,
    bom_id: uuid.UUID,
    line_id: uuid.UUID,
    body: LinePatchIn,
    tenant: WriterDep,
    db: DbDep,
) -> BomOut:
    p = _get_project(db, tenant, project_id)
    bom, r = _get_bom(db, tenant, p, bom_id, lock=True)
    _editable(bom, body.lock_version)
    ln = _get_line(db, bom, line_id)
    sent = body.model_fields_set - {"lock_version"}
    if "spec_version_id" in sent:
        if body.spec_version_id is None:
            raise AppError(422, "spec_version_required", "Choose a datasheet version")
        s = svc.approved_row(db, tenant.organization_id, ln.product_id, body.spec_version_id)
        ln.product_specification_version_id = s.version.id
        ln.description_snapshot = s.description
        ln.hsn_code_snapshot = s.product.hsn_code
    if "quantity" in sent:
        if body.quantity is None:
            raise AppError(422, "quantity_required", "Enter a quantity")
        ln.quantity = body.quantity
    if "unit_code" in sent and body.unit_code is not None:
        ln.unit_code = body.unit_code
    if "supplier_offer_id" in sent and body.supplier_offer_id is not None:
        offer = db.scalar(
            select(SupplierOffer).where(
                SupplierOffer.id == body.supplier_offer_id,
                SupplierOffer.organization_id == tenant.organization_id,
                SupplierOffer.product_id == ln.product_id,
            )
        )
        if offer is None:
            raise AppError(422, "unknown_offer", "That offer is not for this product")
    if "jnm_item_id" in sent and body.jnm_item_id is not None:
        item = jnm_stock.priced(db, tenant.organization_id, [body.jnm_item_id]).get(
            body.jnm_item_id
        )
        if item is None or item.product_id != ln.product_id:
            raise AppError(
                422, "unknown_jnm_item", "That JNM stock item is not offered for this product"
            )
    for f in (
        "price_source",
        "supplier_offer_id",
        "jnm_item_id",
        "manual_unit_price",
        "manual_currency_code",
        "manual_price_reference",
        "tax_rate_percent",
        "fx_rate",
        "fx_source",
        "notes",
    ):
        if f in sent:
            setattr(ln, f, getattr(body, f))
    if ln.price_source == "supplier_offer" and ln.supplier_offer_id is None:
        raise AppError(422, "offer_required", "Choose an offer")
    if ln.price_source == "jnm_inventory" and ln.jnm_item_id is None:
        raise AppError(422, "jnm_item_required", "Choose the JNM stock item")
    if ln.price_source == "manual" and (
        ln.manual_unit_price is None or not ln.manual_currency_code
    ):
        raise AppError(422, "manual_price_required", "Enter the unit price and its currency")
    _touch(bom)
    db.commit()
    return _out(db, bom, r)


@router.delete("/{project_id}/boms/{bom_id}/lines/{line_id}")
def delete_line(
    project_id: uuid.UUID,
    bom_id: uuid.UUID,
    line_id: uuid.UUID,
    tenant: WriterDep,
    db: DbDep,
    lock_version: int = Query(),
) -> BomOut:
    p = _get_project(db, tenant, project_id)
    bom, r = _get_bom(db, tenant, p, bom_id, lock=True)
    _editable(bom, lock_version)
    ln = _get_line(db, bom, line_id)
    _audit(db, tenant, "bom.line_removed", bom, product_id=str(ln.product_id))
    db.delete(ln)
    _touch(bom)
    db.commit()
    return _out(db, bom, r)


@router.post("/{project_id}/boms/{bom_id}/tax")
def set_tax(
    project_id: uuid.UUID, bom_id: uuid.UUID, body: TaxAllIn, tenant: WriterDep, db: DbDep
) -> BomOut:
    p = _get_project(db, tenant, project_id)
    bom, r = _get_bom(db, tenant, p, bom_id, lock=True)
    _editable(bom, body.lock_version)
    for ln in db.scalars(select(BomLine).where(BomLine.bom_id == bom.id)):
        if body.category_code is None or ln.category_code == body.category_code:
            ln.tax_rate_percent = body.tax_rate_percent
    _touch(bom)
    db.commit()
    return _out(db, bom, r)


@router.get("/{project_id}/boms/{bom_id}/lines/{line_id}/offers")
def line_offers(
    project_id: uuid.UUID, bom_id: uuid.UUID, line_id: uuid.UUID, tenant: TenantDep, db: DbDep
) -> list[OfferOption]:
    p = _get_project(db, tenant, project_id)
    bom, _ = _get_bom(db, tenant, p, bom_id)
    ln = _get_line(db, bom, line_id)
    return svc.offer_options(db, tenant.organization_id, ln.product_id, svc.now())
