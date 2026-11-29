"""Housekeeping, run daily as the tsdc-cleanup Cloud Run Job (python -m app.jobs cleanup).

- Uploads that were requested but never completed (the upload URL lives 15 minutes) are
  marked expired after a day and any object that did arrive is deleted.
- Imports left in preview for more than a week expire, and the staging rows of expired and
  cancelled imports are deleted. Published imports keep their rows as the record of what
  was created."""

import uuid
from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.audit import record
from app.auth.sessions import now
from app.db.models import ImportJob, ImportRow, StoredFile
from app.storage.blobstore import BlobStore

PENDING_UPLOAD_HOURS = 24
PREVIEW_DAYS = 7
BATCH = 500


def expire_uploads(db: Session, store: BlobStore, at: datetime) -> int:
    cutoff = at - timedelta(hours=PENDING_UPLOAD_HOURS)
    total = 0
    while True:
        files = db.scalars(
            select(StoredFile)
            .where(StoredFile.status == "pending", StoredFile.created_at < cutoff)
            .order_by(StoredFile.created_at)
            .limit(BATCH)
            .with_for_update(skip_locked=True)
        ).all()
        if not files:
            return total
        per_org: Counter[uuid.UUID] = Counter()
        for f in files:
            store.delete(f.object_key)  # harmless if nothing was ever uploaded
            f.status = "expired"
            f.rejection_reason = "The upload was not completed"
            per_org[f.organization_id] += 1
        for org, count in per_org.items():
            record(
                db,
                action="file.expired",
                resource_type="file",
                resource_id=None,
                organization_id=org,
                actor_user_id=None,
                metadata={"count": count},
            )
        db.commit()
        total += len(files)


def expire_imports(db: Session, at: datetime) -> tuple[int, int]:
    cutoff = at - timedelta(days=PREVIEW_DAYS)
    jobs = db.scalars(
        select(ImportJob)
        .where(ImportJob.status == "previewed", ImportJob.created_at < cutoff)
        .with_for_update(skip_locked=True)
    ).all()
    for job in jobs:
        job.status = "expired"
        job.finished_at = at
        record(
            db,
            action="import.expired",
            resource_type="import",
            resource_id=job.id,
            organization_id=job.organization_id,
            actor_user_id=None,
        )
    db.flush()
    finished = select(ImportJob.id).where(ImportJob.status.in_(("expired", "cancelled")))
    deleted = db.execute(
        delete(ImportRow).where(ImportRow.job_id.in_(finished)).returning(ImportRow.id)
    ).all()
    db.commit()
    return len(jobs), len(deleted)


def run_cleanup(db: Session, store: BlobStore, at: datetime | None = None) -> dict[str, int]:
    at = at or now()
    uploads = expire_uploads(db, store, at)
    imports, rows = expire_imports(db, at)
    return {"uploads_expired": uploads, "imports_expired": imports, "staging_rows_deleted": rows}
