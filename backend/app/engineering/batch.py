"""Batch re-run of string checks, for the `tsdc-engine-batch` Cloud Run Job.

Use it after a datasheet changes or a new engine or ruleset version ships: for every project
revision in one organization, the newest string check is run again with the same request against
the current design and datasheets. Each re-run is a new append-only record with origin "batch" and
`rerun_of` pointing at the run it repeats; nothing is changed or deleted.

Local:   python -m app.engineering.batch --organization <uuid> [--dry-run]
Hosted:  the same command as the Cloud Run Job's args (no GCP resources are created by this code).
The same work is registered as the inline task "engineering.rerun_string_checks".
"""

import argparse
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.audit import record
from app.db.models import CalculationRun, ProjectRevision
from app.engineering.schemas import StringCheckIn
from app.engineering.service import run_string_check
from app.tasks.dispatcher import task

log = logging.getLogger(__name__)


@dataclass
class BatchReport:
    organization_id: str
    considered: int = 0
    rerun: int = 0
    skipped: list[dict[str, str]] = field(default_factory=list)
    status_changes: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "organization_id": self.organization_id,
            "considered": self.considered,
            "rerun": self.rerun,
            "skipped": self.skipped,
            "status_changes": self.status_changes,
        }


def latest_runs(db: Session, org_id: uuid.UUID) -> list[CalculationRun]:
    """The newest string check of each revision in the organization."""
    newest = (
        select(
            CalculationRun.id,
            func.row_number()
            .over(
                partition_by=CalculationRun.project_revision_id,
                order_by=CalculationRun.created_at.desc(),
            )
            .label("n"),
        )
        .where(
            CalculationRun.organization_id == org_id,
            CalculationRun.calculation_type == "string_check",
        )
        .subquery()
    )
    ids = select(newest.c.id).where(newest.c.n == 1)
    return list(
        db.scalars(
            select(CalculationRun)
            .where(CalculationRun.id.in_(ids))
            .order_by(CalculationRun.created_at)
        )
    )


def rerun_string_checks(db: Session, org_id: uuid.UUID, *, dry_run: bool = False) -> BatchReport:
    report = BatchReport(str(org_id))
    for old in latest_runs(db, org_id):
        report.considered += 1
        rev = db.scalar(
            select(ProjectRevision).where(
                ProjectRevision.id == old.project_revision_id,
                ProjectRevision.organization_id == org_id,
            )
        )
        if rev is None:  # pragma: no cover - the composite FK makes this impossible
            report.skipped.append({"run_id": str(old.id), "reason": "revision_missing"})
            continue
        try:
            body = StringCheckIn.model_validate(old.request)
            with db.begin_nested():
                new = run_string_check(db, org_id, rev, body, None, origin="batch", rerun_of=old.id)
                if dry_run:
                    raise _DryRun(new.status)
        except _DryRun as d:
            new_status = d.status
        except AppError as e:
            report.skipped.append({"run_id": str(old.id), "reason": e.code})
            continue
        else:
            new_status = new.status
        report.rerun += 1
        if new_status != old.status:
            report.status_changes.append(
                {"run_id": str(old.id), "from": old.status, "to": new_status}
            )
    if not dry_run and report.rerun:
        record(
            db,
            action="engineering.batch_rerun",
            resource_type="organization",
            resource_id=org_id,
            organization_id=org_id,
            actor_user_id=None,
            metadata={
                "considered": report.considered,
                "rerun": report.rerun,
                "skipped": len(report.skipped),
                "status_changes": len(report.status_changes),
            },
        )
    return report


class _DryRun(Exception):  # noqa: N818 - control flow for rolling back the savepoint
    def __init__(self, status: str) -> None:
        self.status = status


@task("engineering.rerun_string_checks")
def _rerun_task(payload: dict[str, Any]) -> None:
    from app.db.session import _session_factory

    with _session_factory()() as db:
        report = rerun_string_checks(db, uuid.UUID(payload["organization_id"]))
        db.commit()
    log.info("string checks re-run", extra={"report": report.as_dict()})


def main(argv: list[str] | None = None) -> int:
    from app.db.session import _session_factory

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--organization", required=True, type=uuid.UUID)
    ap.add_argument("--dry-run", action="store_true", help="report what would change, save nothing")
    args = ap.parse_args(argv)
    with _session_factory()() as db:
        report = rerun_string_checks(db, args.organization, dry_run=args.dry_run)
        if args.dry_run:
            db.rollback()
        else:
            db.commit()
    print(json.dumps(report.as_dict(), indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
