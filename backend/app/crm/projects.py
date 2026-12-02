"""Projects: a solar system proposal for one customer site, carried through revisions.

A project always starts with revision 1 (a draft). Drafts autosave with optimistic locking
(lock_version): a save that was based on an older version gets 409 revision_conflict instead
of overwriting someone else's work. The workflow is draft -> engineering_review -> released.
Releasing supersedes the previously released revision; released and superseded revisions are
immutable (also enforced by a database trigger). Only one revision can be open at a time.

Writers are the CRM writers; returning or releasing a revision needs owner, admin or engineer.
Autosaves are not audited one by one (they would flood the log); workflow steps are."""

import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import Select, String, cast, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import DbDep
from app.auth.sessions import now
from app.billing import entitlements
from app.catalogue.visibility import like_pattern
from app.crm.estimate import estimate
from app.crm.project_schemas import (
    OPEN_PROJECT_STATUSES,
    Assumptions,
    ProjectIn,
    ProjectOut,
    ProjectPageOut,
    ProjectPatch,
    ProjectSummary,
    ReleaseIn,
    RevisionOut,
    RevisionPatch,
    RevisionSummary,
)
from app.crm.sites import get_site_row
from app.db.models import Customer, Organization, Project, ProjectRevision, Site, User
from app.design.analysis import analyse
from app.design.schemas import DesignIn
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])

WRITERS = ("owner", "admin", "sales", "engineer")
REVIEWERS = ("owner", "admin", "engineer")
WriterDep = Annotated[TenantContext, Depends(require_role(*WRITERS))]
ReviewerDep = Annotated[TenantContext, Depends(require_role(*REVIEWERS))]
PAGE_MAX = 100
OPEN = ("draft", "engineering_review")


def code(number: int | None) -> str:
    return f"PRJ-{number or 0:04d}"


def _audit(db: Session, tenant: TenantContext, action: str, rid: uuid.UUID, **meta: object) -> None:
    record(
        db,
        action=action,
        resource_type="project",
        resource_id=rid,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=dict(meta),
    )


def _summary_stmt(org: uuid.UUID) -> Select[Project, str, str, str | None]:
    return (
        select(Project, Customer.name, Site.name, Site.city)
        .join(Customer, Customer.id == Project.customer_id)
        .join(Site, Site.id == Project.site_id)
        .where(Project.organization_id == org)
    )


def _summary(p: Project, cname: str, sname: str, city: str | None) -> ProjectSummary:
    return ProjectSummary(
        id=p.id,
        number=p.number or 0,
        code=code(p.number),
        name=p.name,
        system_type=p.system_type,
        status=p.status,
        capacity_kwp=p.target_capacity_kwp,
        customer_id=p.customer_id,
        customer_name=cname,
        site_id=p.site_id,
        site_name=sname,
        site_city=city,
        created_at=p.created_at,
        updated_at=p.updated_at,
    )


def _get_project(db: Session, tenant: TenantContext, pid: uuid.UUID) -> Project:
    p = db.scalar(
        select(Project).where(Project.id == pid, Project.organization_id == tenant.organization_id)
    )
    if p is None:
        raise AppError(404, "not_found", "Project not found")
    return p


def _get_revision(db: Session, p: Project, n: int, *, lock: bool = False) -> ProjectRevision:
    stmt = select(ProjectRevision).where(
        ProjectRevision.project_id == p.id,
        ProjectRevision.organization_id == p.organization_id,
        ProjectRevision.revision_number == n,
    )
    r = db.scalar(stmt.with_for_update() if lock else stmt)
    if r is None:
        raise AppError(404, "not_found", "Revision not found")
    return r


def _names(db: Session, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return dict(db.execute(select(User.id, User.full_name).where(User.id.in_(wanted))).all())


def _rev_summary(r: ProjectRevision, names: dict[uuid.UUID, str]) -> RevisionSummary:
    return RevisionSummary(
        id=r.id,
        revision_number=r.revision_number,
        status=r.status,
        created_by_name=names.get(r.created_by) if r.created_by else None,
        created_at=r.created_at,
        updated_at=r.updated_at,
        submitted_at=r.submitted_at,
        released_at=r.released_at,
        released_by_name=names.get(r.released_by) if r.released_by else None,
        release_note=r.release_note,
    )


def _rev_out(db: Session, p: Project, r: ProjectRevision) -> RevisionOut:
    names = _names(db, {r.created_by, r.released_by})
    site = db.scalar(select(Site).where(Site.id == p.site_id))
    a = Assumptions.from_json(r.assumptions)
    return RevisionOut(
        **_rev_summary(r, names).model_dump(),
        project_id=p.id,
        lock_version=r.lock_version,
        editable=r.status == "draft",
        assumptions=a,
        estimate=estimate(a, site.monthly_consumption_kwh if site else None),
    )


def _out(db: Session, tenant: TenantContext, p: Project) -> ProjectOut:
    row = db.execute(_summary_stmt(tenant.organization_id).where(Project.id == p.id)).one()
    site = db.scalar(select(Site).where(Site.id == p.site_id))
    revs = list(
        db.scalars(
            select(ProjectRevision)
            .where(ProjectRevision.project_id == p.id)
            .order_by(ProjectRevision.revision_number.desc())
        )
    )
    names = _names(db, {r.created_by for r in revs} | {r.released_by for r in revs})
    current = next((r for r in revs if r.status in OPEN), revs[0])
    return ProjectOut(
        **_summary(*row).model_dump(),
        notes=p.notes,
        currency_code=p.currency_code,
        site_monthly_consumption_kwh=site.monthly_consumption_kwh if site else None,
        site_roof_area_m2=site.roof_area_m2 if site else None,
        revisions=[_rev_summary(r, names) for r in revs],
        current_revision=_rev_out(db, p, current),
    )


def _sync_capacity(p: Project, assumptions: Mapping[str, object]) -> None:
    cap = assumptions.get("capacity_kwp")
    p.target_capacity_kwp = None if cap is None else Decimal(str(cap))


# ------------------------------------------------------------------ projects
@router.get("")
def list_projects(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    state: Annotated[
        str, Query(pattern="^(open|all|draft|active|on_hold|won|lost|completed|archived)$")
    ] = "open",
    customer_id: uuid.UUID | None = None,
    site_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 50,
    cursor: Annotated[int | None, Query(ge=1)] = None,
) -> ProjectPageOut:
    stmt = _summary_stmt(tenant.organization_id)
    if state == "open":
        stmt = stmt.where(Project.status.in_(OPEN_PROJECT_STATUSES))
    elif state != "all":
        stmt = stmt.where(Project.status == state)
    if customer_id is not None:
        stmt = stmt.where(Project.customer_id == customer_id)
    if site_id is not None:
        stmt = stmt.where(Project.site_id == site_id)
    if q:
        pat = like_pattern(q)
        digits = "".join(ch for ch in q if ch.isdigit())
        conds: list[ColumnElement[bool]] = [
            Project.name.ilike(pat, escape="\\"),
            Customer.name.ilike(pat, escape="\\"),
            Site.name.ilike(pat, escape="\\"),
            Site.city.ilike(pat, escape="\\"),
        ]
        if digits and q.strip().upper().removeprefix("PRJ-").strip("- ").isdigit():
            conds.append(cast(Project.number, String) == str(int(digits)))
        stmt = stmt.where(or_(*conds))
    if cursor is not None:
        stmt = stmt.where(Project.number < cursor)
    rows = db.execute(stmt.order_by(Project.number.desc()).limit(limit + 1)).all()
    items = [_summary(*row) for row in rows[:limit]]
    nxt = str(items[-1].number) if len(rows) > limit else None
    return ProjectPageOut(items=items, next_cursor=nxt)


def start_project(
    db: Session,
    tenant: TenantContext,
    site: Site,
    customer: Customer,
    *,
    name: str | None,
    system_type: str,
    notes: str | None,
    assumptions: dict[str, str | None],
) -> Project:
    """Number and add a project with its first draft revision. Checks the plan's project limit
    and audits; the caller commits. Also used when a won lead is converted."""
    if site.status != "active" or customer.status != "active":
        raise AppError(
            409, "site_archived", "Restore the site and its customer before starting a project"
        )
    # Serialize numbering per organization; the unique constraint is the backstop.
    db.execute(
        select(Organization.id).where(Organization.id == tenant.organization_id).with_for_update()
    )
    entitlements.check(db, tenant.organization_id, "active_projects")
    number = (
        db.scalar(
            select(func.max(Project.number)).where(
                Project.organization_id == tenant.organization_id
            )
        )
        or 0
    ) + 1
    if not name:
        cap = assumptions.get("capacity_kwp")
        name = f"{site.name} {cap} kWp" if cap else site.name
    p = Project(
        organization_id=tenant.organization_id,
        number=number,
        customer_id=customer.id,
        site_id=site.id,
        name=name,
        system_type=system_type,
        country_code=site.country_code or customer.country_code,
        currency_code="INR" if (site.country_code or "IN") == "IN" else None,
        notes=notes,
        created_by=tenant.user_id,
    )
    _sync_capacity(p, assumptions)
    db.add(p)
    db.flush()
    db.add(
        ProjectRevision(
            organization_id=tenant.organization_id,
            project_id=p.id,
            revision_number=1,
            assumptions=assumptions,
            created_by=tenant.user_id,
        )
    )
    _audit(db, tenant, "project.created", p.id, site_id=str(site.id), number=number)
    return p


@router.post("", status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectIn, tenant: WriterDep, db: DbDep) -> ProjectOut:
    site, _ = get_site_row(db, tenant, body.site_id)
    customer = db.scalar(select(Customer).where(Customer.id == site.customer_id))
    if customer is None:
        raise AppError(
            409, "site_archived", "Restore the site and its customer before starting a project"
        )
    p = start_project(
        db,
        tenant,
        site,
        customer,
        name=body.name,
        system_type=body.system_type,
        notes=body.notes,
        assumptions=body.assumptions.to_json(),
    )
    db.commit()
    db.refresh(p)
    return _out(db, tenant, p)


@router.get("/{project_id}")
def get_project(project_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> ProjectOut:
    return _out(db, tenant, _get_project(db, tenant, project_id))


@router.patch("/{project_id}")
def update_project(
    project_id: uuid.UUID, body: ProjectPatch, tenant: WriterDep, db: DbDep
) -> ProjectOut:
    p = _get_project(db, tenant, project_id)
    changed = body.model_fields_set
    for field in ("name", "system_type", "status"):
        if field in changed and getattr(body, field) is None:
            raise AppError(422, "invalid_value", f"{field} cannot be empty")
    if "name" in changed:
        name = (body.name or "").strip()
        if not name:
            raise AppError(422, "invalid_name", "The project name is required")
        p.name = name
    reopening = (
        "status" in changed
        and p.status not in entitlements.ACTIVE_PROJECT_STATUSES
        and body.status in entitlements.ACTIVE_PROJECT_STATUSES
    )
    if reopening:
        entitlements.check(db, tenant.organization_id, "active_projects")
    for field in ("system_type", "status", "notes"):
        if field in changed:
            setattr(p, field, getattr(body, field))
    if changed:
        if "status" in changed:
            _audit(db, tenant, "project.status_changed", p.id, status=body.status)
        if changed - {"status"}:
            _audit(db, tenant, "project.updated", p.id, fields=sorted(changed - {"status"}))
    db.commit()
    db.refresh(p)
    return _out(db, tenant, p)


# ------------------------------------------------------------------ revisions
@router.post("/{project_id}/revisions", status_code=status.HTTP_201_CREATED)
def new_revision(project_id: uuid.UUID, tenant: WriterDep, db: DbDep) -> RevisionOut:
    p = _get_project(db, tenant, project_id)
    db.execute(select(Project.id).where(Project.id == p.id).with_for_update())
    revs = list(
        db.scalars(
            select(ProjectRevision)
            .where(ProjectRevision.project_id == p.id)
            .order_by(ProjectRevision.revision_number.desc())
        )
    )
    if any(r.status in OPEN for r in revs):
        raise AppError(
            409,
            "open_revision_exists",
            "Finish or release the open revision before starting another",
        )
    latest = revs[0]
    r = ProjectRevision(
        organization_id=p.organization_id,
        project_id=p.id,
        revision_number=latest.revision_number + 1,
        assumptions=dict(latest.assumptions),
        design_data=dict(latest.design_data),
        created_by=tenant.user_id,
    )
    db.add(r)
    db.flush()
    _audit(db, tenant, "project.revision_created", p.id, revision=r.revision_number)
    db.commit()
    db.refresh(r)
    return _rev_out(db, p, r)


@router.get("/{project_id}/revisions/{number}")
def get_revision(project_id: uuid.UUID, number: int, tenant: TenantDep, db: DbDep) -> RevisionOut:
    p = _get_project(db, tenant, project_id)
    return _rev_out(db, p, _get_revision(db, p, number))


@router.patch("/{project_id}/revisions/{number}")
def save_revision(
    project_id: uuid.UUID, number: int, body: RevisionPatch, tenant: WriterDep, db: DbDep
) -> RevisionOut:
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
    r.assumptions = body.assumptions.to_json()
    r.lock_version += 1
    _sync_capacity(p, r.assumptions)
    db.commit()
    db.refresh(r)
    return _rev_out(db, p, r)


def _transition(
    db: Session,
    tenant: TenantContext,
    project_id: uuid.UUID,
    number: int,
    *,
    expect: str,
    action: str,
) -> tuple[Project, ProjectRevision]:
    p = _get_project(db, tenant, project_id)
    r = _get_revision(db, p, number, lock=True)
    if r.status != expect:
        raise AppError(
            409,
            "invalid_revision_state",
            f"This revision is {r.status.replace('_', ' ')}, so it cannot be {action}",
        )
    return p, r


@router.post("/{project_id}/revisions/{number}/submit")
def submit_revision(
    project_id: uuid.UUID, number: int, tenant: WriterDep, db: DbDep
) -> RevisionOut:
    p, r = _transition(db, tenant, project_id, number, expect="draft", action="submitted")
    if r.assumptions.get("capacity_kwp") is None:
        raise AppError(422, "capacity_required", "Set the system capacity before review")
    if r.design_data:
        found = analyse(DesignIn.model_validate(r.design_data)).issue_count
        if found:
            raise AppError(
                422,
                "design_has_issues",
                f"Fix the {found} layout issue{'s' if found != 1 else ''} before review",
                details={"issue_count": found},
            )
    r.status = "engineering_review"
    r.submitted_at = now()
    r.lock_version += 1
    if p.status == "draft":
        p.status = "active"
    _audit(db, tenant, "project.revision_submitted", p.id, revision=number)
    db.commit()
    db.refresh(r)
    return _rev_out(db, p, r)


@router.post("/{project_id}/revisions/{number}/return")
def return_revision(
    project_id: uuid.UUID, number: int, tenant: ReviewerDep, db: DbDep
) -> RevisionOut:
    p, r = _transition(
        db, tenant, project_id, number, expect="engineering_review", action="returned"
    )
    r.status = "draft"
    r.submitted_at = None
    r.lock_version += 1
    _audit(db, tenant, "project.revision_returned", p.id, revision=number)
    db.commit()
    db.refresh(r)
    return _rev_out(db, p, r)


@router.post("/{project_id}/revisions/{number}/release")
def release_revision(
    project_id: uuid.UUID, number: int, body: ReleaseIn, tenant: ReviewerDep, db: DbDep
) -> RevisionOut:
    p, r = _transition(
        db, tenant, project_id, number, expect="engineering_review", action="released"
    )
    previous = db.scalar(
        select(ProjectRevision)
        .where(ProjectRevision.project_id == p.id, ProjectRevision.status == "released")
        .with_for_update()
    )
    if previous is not None:
        previous.status = "superseded"
        db.flush()
    r.status = "released"
    r.released_at = now()
    r.released_by = tenant.user_id
    r.release_note = body.note
    _audit(
        db,
        tenant,
        "project.revision_released",
        p.id,
        revision=number,
        superseded=previous.revision_number if previous else None,
    )
    db.commit()
    db.refresh(r)
    return _rev_out(db, p, r)
