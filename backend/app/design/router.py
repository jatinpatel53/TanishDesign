"""Roof layout for a project revision: GET and PUT the design document.

The design lives in project_revisions.design_data, so it is versioned, released and frozen with
the revision (the database trigger keeps released revisions immutable). Saves share the revision's
lock_version with the assumptions autosave, so two tabs cannot overwrite each other.

Rule breaks (a module in the setback, on an obstacle, ...) do not block a save, so autosave never
loses work; they are returned as issues and block sending the revision for review.
"""

import uuid
from decimal import Decimal

from fastapi import APIRouter
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.auth.deps import DbDep
from app.catalogue.visibility import product_visible
from app.crm.projects import WriterDep, _get_project, _get_revision, _sync_capacity
from app.db.models import Product, Project, ProjectRevision
from app.design.analysis import analyse
from app.design.schemas import DesignIn, DesignOut, DesignPut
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


def _check_product(db: Session, tenant: TenantContext, d: DesignIn) -> None:
    if d.module is None or d.module.product_id is None:
        return
    found = db.scalar(
        select(Product.id).where(
            Product.id == d.module.product_id, product_visible(tenant.organization_id)
        )
    )
    if found is None:
        raise AppError(422, "unknown_product", "The chosen module is not in your catalogue")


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
    _check_product(db, tenant, body.design)
    r.design_data = body.design.model_dump(mode="json")
    r.lock_version += 1
    analysis = analyse(body.design)
    # Once modules are placed, the layout is the source of the system size.
    if analysis.module_count and analysis.capacity_kwp is not None:
        assumptions = dict(r.assumptions)
        assumptions["capacity_kwp"] = format(Decimal(str(analysis.capacity_kwp)).normalize(), "f")
        r.assumptions = assumptions
        _sync_capacity(p, assumptions)
    db.commit()
    db.refresh(r)
    return _out(p, r, body.design)
