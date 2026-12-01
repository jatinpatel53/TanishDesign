"""Roof layout for a project revision: GET and PUT the design document.

The design lives in project_revisions.design_data, so it is versioned, released and frozen with
the revision (the database trigger keeps released revisions immutable). Saves share the revision's
lock_version with the assumptions autosave, so two tabs cannot overwrite each other.

Rule breaks (a module in the setback, on an obstacle, ...) do not block a save, so autosave never
loses work; they are returned as issues and block sending the revision for review.
"""

import uuid
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.auth.deps import DbDep
from app.catalogue.visibility import product_visible
from app.crm.projects import WriterDep, _get_project, _get_revision, _sync_capacity
from app.db.models import (
    Manufacturer,
    Product,
    ProductCategory,
    Project,
    ProjectRevision,
    SpecVersion,
    StoredFile,
)
from app.design.analysis import analyse
from app.design.schemas import DesignIn, DesignOut, DesignPut, ModuleSpec
from app.tenancy.context import TenantContext, TenantDep

router = APIRouter(prefix="/api/v1/projects", tags=["design"])


def load_design(r: ProjectRevision) -> DesignIn:
    """The stored document, or an empty design for revisions saved before Phase 4."""
    try:
        return DesignIn.model_validate(r.design_data or {})
    except ValidationError:
        # Never expected: every write goes through DesignIn. Fail loudly instead of guessing.
        raise AppError(
            500, "design_unreadable", "This revision's design could not be read"
        ) from None


def _out(p: Project, r: ProjectRevision, d: DesignIn) -> DesignOut:
    return DesignOut(
        project_id=p.id,
        revision_number=r.revision_number,
        lock_version=r.lock_version,
        editable=r.status == "draft",
        design=d,
        analysis=analyse(d),
    )


def _mm_to_m(v: object) -> float | None:
    try:
        n = Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None
    return float(n / 1000) if n > 0 else None


def _catalogue_module(db: Session, tenant: TenantContext, d: DesignIn) -> DesignIn:
    """Replace a catalogue module's size and power with its approved datasheet values."""
    m = d.module
    if m is None or (m.product_id is None and m.spec_version_id is None):
        return d
    if m.product_id is None or m.spec_version_id is None:
        raise AppError(
            422, "module_version_required", "A catalogue module needs its product and spec version"
        )
    row = db.execute(
        select(Product, ProductCategory.code, Manufacturer.name, SpecVersion)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .join(SpecVersion, SpecVersion.product_id == Product.id)
        .where(
            Product.id == m.product_id,
            SpecVersion.id == m.spec_version_id,
            product_visible(tenant.organization_id),
        )
    ).first()
    if row is None:
        raise AppError(422, "unknown_product", "The chosen module is not in your catalogue")
    product, category, maker, version = row
    if category != "pv_module":
        raise AppError(422, "not_a_module", "The chosen product is not a PV module")
    # Retired versions stay usable so older drafts keep working; drafts never are.
    if version.status not in ("approved", "retired"):
        raise AppError(
            422, "module_not_approved", "Only approved datasheet versions can be used in a design"
        )
    spec = version.specification or {}
    a, b = _mm_to_m(spec.get("length_mm")), _mm_to_m(spec.get("width_mm"))
    power = spec.get("pmax_w")
    if a is None or b is None:
        raise AppError(422, "module_size_missing", "The module's datasheet has no length or width")
    try:
        power_w = float(Decimal(str(power))) if power is not None else None
    except (InvalidOperation, ValueError):
        power_w = None
    name = " ".join(x for x in (maker, product.model) if x)
    module = ModuleSpec(
        product_id=product.id,
        spec_version_id=version.id,
        name=f"{name} (v{version.version_number})"[:200],
        length_m=max(a, b),
        width_m=min(a, b),
        power_w=power_w,
    )
    return d.model_copy(update={"module": module})


def _check_basemap(db: Session, tenant: TenantContext, d: DesignIn) -> None:
    """An uploaded site photo must be one of this company's own, finished uploads."""
    b = d.basemap
    if b is None or b.file_id is None:
        return
    ok = db.scalar(
        select(StoredFile.id).where(
            StoredFile.id == b.file_id,
            StoredFile.organization_id == tenant.organization_id,
            StoredFile.purpose == "site_image",
            StoredFile.status == "ready",
        )
    )
    if ok is None:
        raise AppError(422, "unknown_site_image", "The site photo was not found. Upload it again.")


@router.get("/{project_id}/revisions/{number}/design")
def get_design(project_id: uuid.UUID, number: int, tenant: TenantDep, db: DbDep) -> DesignOut:
    p = _get_project(db, tenant, project_id)
    r = _get_revision(db, p, number)
    return _out(p, r, load_design(r))


@router.put("/{project_id}/revisions/{number}/design")
def save_design(
    project_id: uuid.UUID, number: int, body: DesignPut, tenant: WriterDep, db: DbDep
) -> DesignOut:
    p = _get_project(db, tenant, project_id)
    r = _get_revision(db, p, number, lock=True)
    if r.status != "draft":
        raise AppError(
            409, "revision_locked", "This revision is not a draft, so it cannot be edited"
        )
    if body.lock_version != r.lock_version:
        raise AppError(
            409,
            "revision_conflict",
            "Someone else saved this revision. Reload to see their changes.",
            details={"current_lock_version": r.lock_version},
        )
    _check_basemap(db, tenant, body.design)
    design = _catalogue_module(db, tenant, body.design)
    r.design_data = design.model_dump(mode="json")
    r.lock_version += 1
    analysis = analyse(design)
    # Once modules are placed, the layout is the source of the system size.
    if analysis.module_count and analysis.capacity_kwp is not None:
        assumptions = dict(r.assumptions)
        assumptions["capacity_kwp"] = format(Decimal(str(analysis.capacity_kwp)).normalize(), "f")
        r.assumptions = assumptions
        _sync_capacity(p, assumptions)
    db.commit()
    db.refresh(r)
    return _out(p, r, design)
