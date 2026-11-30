"""Engineering checks for a project revision: run a string check, list and read recorded runs.

Runs are append-only records. Running a check never changes the revision, so it is allowed on any
revision, including released ones (useful when a datasheet changes after release).
"""

import uuid

from fastapi import APIRouter, status
from sqlalchemy import select

import app.engineering.batch  # noqa: F401  (registers the re-run task)
from app.api.errors import AppError
from app.audit import record
from app.auth.deps import DbDep
from app.crm.projects import WriterDep, _get_project, _get_revision
from app.db.models import CalculationRun, ProjectRevision, User
from app.engineering.schemas import FindingOut, RunOut, RunSummary, StringCheckIn
from app.engineering.service import inverter_name, run_string_check
from app.tenancy.context import TenantDep

router = APIRouter(prefix="/api/v1/projects", tags=["engineering"])


def _summary(run: CalculationRun, number: int, who: str | None) -> RunSummary:
    return RunSummary(
        id=run.id,
        revision_number=number,
        status=run.status,
        calculation_type=run.calculation_type,
        engine_version=run.engine_version,
        ruleset_id=run.ruleset_id,
        ruleset_version=run.ruleset_version,
        inverter_name=inverter_name(run),
        origin=run.origin,
        created_by_name=who,
        created_at=run.created_at,
    )


def _out(run: CalculationRun, number: int, who: str | None) -> RunOut:
    return RunOut(
        **_summary(run, number, who).model_dump(),
        method=run.method,
        request=run.request,
        input_snapshot=run.input_snapshot,
        outputs=run.output_snapshot,
        findings=[FindingOut(**f) for f in run.findings],
        assumptions=run.assumptions,
        rerun_of=run.rerun_of,
    )


@router.post("/{project_id}/revisions/{number}/string-checks", status_code=status.HTTP_201_CREATED)
def create_string_check(
    project_id: uuid.UUID, number: int, body: StringCheckIn, tenant: WriterDep, db: DbDep
) -> RunOut:
    p = _get_project(db, tenant, project_id)
    r = _get_revision(db, p, number)
    run = run_string_check(db, tenant.organization_id, r, body, tenant.user_id)
    record(
        db,
        action="engineering.string_check_run",
        resource_type="calculation_run",
        resource_id=run.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"project_id": str(p.id), "revision": number, "status": run.status},
    )
    db.commit()
    db.refresh(run)
    who = db.scalar(select(User.full_name).where(User.id == tenant.user_id))
    return _out(run, number, who)


@router.get("/{project_id}/string-checks")
def list_string_checks(project_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> list[RunSummary]:
    p = _get_project(db, tenant, project_id)
    rows = db.execute(
        select(CalculationRun, ProjectRevision.revision_number, User.full_name)
        .join(
            ProjectRevision,
            (ProjectRevision.id == CalculationRun.project_revision_id)
            & (ProjectRevision.organization_id == CalculationRun.organization_id),
        )
        .outerjoin(User, User.id == CalculationRun.created_by)
        .where(
            ProjectRevision.project_id == p.id,
            CalculationRun.organization_id == tenant.organization_id,
        )
        .order_by(CalculationRun.created_at.desc())
        .limit(50)
    ).all()
    return [_summary(run, n, who) for run, n, who in rows]


@router.get("/{project_id}/string-checks/{run_id}")
def get_string_check(
    project_id: uuid.UUID, run_id: uuid.UUID, tenant: TenantDep, db: DbDep
) -> RunOut:
    p = _get_project(db, tenant, project_id)
    row = db.execute(
        select(CalculationRun, ProjectRevision.revision_number, User.full_name)
        .join(ProjectRevision, ProjectRevision.id == CalculationRun.project_revision_id)
        .outerjoin(User, User.id == CalculationRun.created_by)
        .where(
            CalculationRun.id == run_id,
            CalculationRun.organization_id == tenant.organization_id,
            ProjectRevision.project_id == p.id,
        )
    ).first()
    if row is None:
        raise AppError(404, "not_found", "Check run not found")
    run, n, who = row
    return _out(run, n, who)
