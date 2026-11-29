"""Catalogue import workflow: file -> staged rows (preview) -> publish (one transaction).

Publishing creates draft products only; approved data is never touched, and every created
product still needs review before it can be used. A failed publish rolls back completely."""

import hashlib
import uuid
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.audit import record
from app.auth.sessions import now
from app.db.models import ImportJob, ImportRow, Manufacturer, Product, SpecVersion, StoredFile
from app.imports.parsing import ImportFileError, read_table
from app.imports.products import IMPORTER_VERSION, Lookup, check_columns, check_rows
from app.storage.blobstore import BlobStore
from app.tenancy.context import TenantContext


def _audit(db: Session, tenant: TenantContext, action: str, job: ImportJob, **meta: Any) -> None:
    record(
        db,
        action=action,
        resource_type="import",
        resource_id=job.id,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=meta,
    )


def get_job(db: Session, tenant: TenantContext, job_id: uuid.UUID, lock: bool = False) -> ImportJob:
    q = select(ImportJob).where(
        ImportJob.id == job_id, ImportJob.organization_id == tenant.organization_id
    )
    job = db.scalar(q.with_for_update() if lock else q)
    if job is None:
        raise AppError(404, "not_found", "Import not found")
    return job


def create_import(
    db: Session, store: BlobStore, tenant: TenantContext, file_id: uuid.UUID
) -> tuple[ImportJob, bool]:
    """Returns (job, created). One import per file: asking again returns the same import."""
    f = db.scalar(
        select(StoredFile).where(
            StoredFile.id == file_id,
            StoredFile.organization_id == tenant.organization_id,
            StoredFile.purpose == "catalogue_import",
        )
    )
    if f is None or f.status != "ready":
        raise AppError(422, "invalid_file", "Upload a CSV or Excel file first")
    existing = db.scalar(select(ImportJob).where(ImportJob.file_id == f.id))
    if existing is not None:
        return existing, False

    data = store.read_all(f.object_key)
    job = ImportJob(
        id=uuid.uuid4(),
        organization_id=tenant.organization_id,
        file_id=f.id,
        status="previewed",
        file_sha256=hashlib.sha256(data).hexdigest(),
        importer_version=IMPORTER_VERSION,
        created_by=tenant.user_id,
    )
    rows: list[dict[str, Any]] = []
    try:
        headers, table = read_table(data, f.content_type)
        check_columns(headers)
    except ImportFileError as exc:
        job.status = "failed"
        job.error = str(exc)
        job.finished_at = now()
    else:
        checked = check_rows(table, Lookup.load(db, tenant.organization_id))
        job.columns = headers
        job.total_rows = len(checked)
        job.valid_rows = sum(c.status == "valid" for c in checked)
        job.error_rows = sum(c.status == "error" for c in checked)
        job.duplicate_rows = sum(c.status == "duplicate" for c in checked)
        rows = [
            {
                "job_id": job.id,
                "row_number": c.row_number,
                "status": c.status,
                "raw": c.raw,
                "data": c.data,
                "errors": c.errors,
                "duplicate_of_product_id": c.duplicate_of_product_id,
                "duplicate_of_row": c.duplicate_of_row,
            }
            for c in checked
        ]
    db.add(job)
    try:
        db.flush()
    except IntegrityError:  # the same file was imported at the same moment
        db.rollback()
        again = db.scalar(select(ImportJob).where(ImportJob.file_id == file_id))
        if again is None:
            raise
        return again, False
    if rows:
        db.execute(insert(ImportRow), rows)
    _audit(
        db,
        tenant,
        "import.created",
        job,
        file_id=str(f.id),
        status=job.status,
        rows=job.total_rows,
        valid=job.valid_rows,
        errors=job.error_rows,
        duplicates=job.duplicate_rows,
    )
    db.commit()
    return job, True


def publish(db: Session, tenant: TenantContext, job_id: uuid.UUID) -> ImportJob:
    job = get_job(db, tenant, job_id, lock=True)
    if job.status == "published":
        return job  # publishing twice is harmless
    if job.status != "previewed":
        raise AppError(409, "import_not_publishable", f"A {job.status} import cannot be published")
    rows = db.scalars(
        select(ImportRow)
        .where(ImportRow.job_id == job.id, ImportRow.status == "valid")
        .order_by(ImportRow.row_number)
    ).all()
    if not rows:
        raise AppError(409, "nothing_to_publish", "No rows are ready to import")

    # Re-check against the catalogue as it is now: products may have been added since preview.
    lk = Lookup.load(db, tenant.organization_id)
    new_manufacturers: list[Manufacturer] = []
    products: list[Product] = []
    versions: list[SpecVersion] = []
    # Rows are marked only after the products exist (their ids are foreign keys).
    created: list[tuple[ImportRow, uuid.UUID]] = []
    dups: list[tuple[ImportRow, uuid.UUID]] = []
    for r in rows:
        d = r.data or {}
        man_id: uuid.UUID | None = None
        if d.get("manufacturer_normalized"):
            man_id = lk.manufacturers.get(d["manufacturer_normalized"])
            if man_id is None:
                m = Manufacturer(
                    id=uuid.uuid4(),
                    name=d["manufacturer_name"],
                    normalized_name=d["manufacturer_normalized"],
                    owner_organization_id=tenant.organization_id,
                )
                new_manufacturers.append(m)
                man_id = lk.manufacturers[m.normalized_name] = m.id
        mpn, sku = d.get("normalized_mpn"), d.get("sku")
        dup = (lk.by_mpn.get((man_id, mpn)) if man_id and mpn else None) or (
            lk.by_sku.get(sku) if sku else None
        )
        if dup is not None:
            dups.append((r, dup))
            continue
        pid = uuid.uuid4()
        products.append(
            Product(
                id=pid,
                category_id=lk.categories[d["category_code"]],
                manufacturer_id=man_id,
                model=d["model"],
                mpn=d.get("mpn"),
                normalized_mpn=mpn,
                sku=sku,
                gtin=d.get("gtin"),
                hsn_code=d.get("hsn_code"),
                country_of_origin=d.get("country_of_origin"),
                owner_organization_id=tenant.organization_id,
            )
        )
        versions.append(
            SpecVersion(
                product_id=pid,
                version_number=1,
                specification=d.get("specification") or {},
                source_reference=d.get("source_reference"),
                created_by=tenant.user_id,
                last_edited_by=tenant.user_id,
            )
        )
        if man_id and mpn:
            lk.by_mpn[(man_id, mpn)] = pid
        if sku:
            lk.by_sku[sku] = pid
        created.append((r, pid))

    try:
        db.add_all(new_manufacturers)
        db.flush()
        db.add_all(products)
        db.flush()
        db.add_all(versions)
        for r, pid in created:
            r.status = "created"
            r.product_id = pid
        for r, dup in dups:
            r.status = "duplicate"
            r.duplicate_of_product_id = dup
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(
            409, "publish_conflict", "The catalogue changed while importing. Try publishing again."
        ) from exc

    job.created_rows = len(products)
    job.valid_rows = 0
    job.duplicate_rows += len(rows) - len(products)
    job.status = "published"
    job.published_by = tenant.user_id
    job.published_at = job.finished_at = now()
    _audit(
        db,
        tenant,
        "import.published",
        job,
        products_created=len(products),
        manufacturers_created=len(new_manufacturers),
        duplicates=job.duplicate_rows,
        skipped_errors=job.error_rows,
    )
    db.commit()
    return job


def cancel(db: Session, tenant: TenantContext, job_id: uuid.UUID) -> ImportJob:
    job = get_job(db, tenant, job_id, lock=True)
    if job.status == "cancelled":
        return job
    if job.status != "previewed":
        raise AppError(409, "import_not_cancellable", f"A {job.status} import cannot be cancelled")
    job.status = "cancelled"
    job.finished_at = now()
    _audit(db, tenant, "import.cancelled", job)
    db.commit()
    return job
