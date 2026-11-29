"""Catalogue import (upload -> preview -> publish) and CSV export."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import Response as RawResponse
from sqlalchemy import and_, or_, select

from app.api.errors import AppError
from app.api.pagination import decode_cursor, encode_cursor
from app.audit import record
from app.auth.deps import DbDep
from app.catalogue.specs import fields_for
from app.catalogue.visibility import product_visible
from app.db.models import (
    ImportJob,
    ImportRow,
    Manufacturer,
    Product,
    ProductCategory,
    SpecVersion,
    StoredFile,
)
from app.exports.csvfile import Cell, csv_response
from app.imports import service
from app.imports.products import template_columns
from app.imports.schemas import (
    ImportIn,
    ImportOut,
    ImportPageOut,
    ImportRowOut,
    ImportRowPageOut,
    row_extra,
)
from app.storage.blobstore import BlobStore, get_blobstore
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/catalogue", tags=["catalogue import and export"])
EditorDep = Annotated[TenantContext, Depends(require_role("owner", "admin", "catalogue_editor"))]
BlobStoreDep = Annotated[BlobStore, Depends(get_blobstore)]
EXPORT_MAX_ROWS = 20000


def _out(job: ImportJob, filename: str) -> ImportOut:
    return ImportOut(
        id=job.id,
        kind=job.kind,
        status=job.status,
        filename=filename,
        file_sha256=job.file_sha256,
        importer_version=job.importer_version,
        columns=job.columns,
        total_rows=job.total_rows,
        valid_rows=job.valid_rows,
        error_rows=job.error_rows,
        duplicate_rows=job.duplicate_rows,
        created_rows=job.created_rows,
        error=job.error,
        created_by=job.created_by,
        created_at=job.created_at,
        published_by=job.published_by,
        published_at=job.published_at,
    )


def _filename(db: DbDep, job: ImportJob) -> str:
    return db.scalar(select(StoredFile.original_filename).where(StoredFile.id == job.file_id)) or ""


def _known_category(db: DbDep, category: str | None) -> None:
    if category is None:
        return
    found = db.scalar(
        select(ProductCategory.id).where(
            ProductCategory.code == category, ProductCategory.is_active.is_(True)
        )
    )
    if found is None:
        raise AppError(422, "unknown_category", "Unknown product category")


# ---------------------------------------------------------------- import
@router.get("/imports/template.csv")
def import_template(tenant: TenantDep, db: DbDep, category: str | None = None) -> RawResponse:
    _known_category(db, category)
    cols = template_columns(category)
    name = f"catalogue-import-{category or 'template'}.csv"
    return csv_response(name, cols, [])


@router.post("/imports", status_code=status.HTTP_201_CREATED)
def create_import(
    body: ImportIn, tenant: EditorDep, db: DbDep, store: BlobStoreDep, response: Response
) -> ImportOut:
    job, created = service.create_import(db, store, tenant, body.file_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return _out(job, _filename(db, job))


@router.get("/imports")
def list_imports(
    tenant: EditorDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
) -> ImportPageOut:
    stmt = (
        select(ImportJob, StoredFile.original_filename)
        .join(StoredFile, StoredFile.id == ImportJob.file_id)
        .where(ImportJob.organization_id == tenant.organization_id)
    )
    if cursor:
        ts, jid = decode_cursor(cursor)
        stmt = stmt.where(
            or_(ImportJob.created_at < ts, and_(ImportJob.created_at == ts, ImportJob.id < jid))
        )
    rows = db.execute(
        stmt.order_by(ImportJob.created_at.desc(), ImportJob.id.desc()).limit(limit + 1)
    ).all()
    page = rows[:limit]
    nxt = encode_cursor(page[-1][0].created_at, page[-1][0].id) if len(rows) > limit else None
    return ImportPageOut(items=[_out(j, n) for j, n in page], next_cursor=nxt)


@router.get("/imports/{job_id}")
def get_import(job_id: uuid.UUID, tenant: EditorDep, db: DbDep) -> ImportOut:
    job = service.get_job(db, tenant, job_id)
    return _out(job, _filename(db, job))


@router.get("/imports/{job_id}/rows")
def import_rows(
    job_id: uuid.UUID,
    tenant: EditorDep,
    db: DbDep,
    row_status: Annotated[
        Literal["valid", "error", "duplicate", "created"] | None, Query(alias="status")
    ] = None,
    after: Annotated[int | None, Query(ge=0)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> ImportRowPageOut:
    job = service.get_job(db, tenant, job_id)
    stmt = select(ImportRow).where(ImportRow.job_id == job.id)
    if row_status:
        stmt = stmt.where(ImportRow.status == row_status)
    if after is not None:
        stmt = stmt.where(ImportRow.row_number > after)
    rows = db.scalars(stmt.order_by(ImportRow.row_number).limit(limit + 1)).all()
    page = rows[:limit]
    items = []
    for r in page:
        new_man, spec_fields = row_extra(r.data)
        items.append(
            ImportRowOut(
                row_number=r.row_number,
                status=r.status,
                raw=r.raw,
                errors=r.errors,
                new_manufacturer=new_man and r.status == "valid",
                spec_fields=spec_fields,
                duplicate_of_product_id=r.duplicate_of_product_id,
                duplicate_of_row=r.duplicate_of_row,
                product_id=r.product_id,
            )
        )
    nxt = page[-1].row_number if len(rows) > limit else None
    return ImportRowPageOut(items=items, next_after=nxt)


@router.post("/imports/{job_id}/publish")
def publish_import(job_id: uuid.UUID, tenant: EditorDep, db: DbDep) -> ImportOut:
    job = service.publish(db, tenant, job_id)
    return _out(job, _filename(db, job))


@router.post("/imports/{job_id}/cancel")
def cancel_import(job_id: uuid.UUID, tenant: EditorDep, db: DbDep) -> ImportOut:
    job = service.cancel(db, tenant, job_id)
    return _out(job, _filename(db, job))


# ---------------------------------------------------------------- export
@router.get("/export.csv")
def export_products(
    tenant: TenantDep,
    db: DbDep,
    category: str | None = None,
    scope: Literal["all", "organization", "global"] = "all",
) -> RawResponse:
    """Products with their approved data. With a category, the approved specification is
    included and the columns match that category's import template."""
    _known_category(db, category)
    stmt = (
        select(Product, ProductCategory.code, Manufacturer.name, SpecVersion)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .outerjoin(
            SpecVersion,
            and_(SpecVersion.product_id == Product.id, SpecVersion.status == "approved"),
        )
        .where(product_visible(tenant.organization_id))
    )
    if scope == "organization":
        stmt = stmt.where(Product.owner_organization_id == tenant.organization_id)
    elif scope == "global":
        stmt = stmt.where(Product.owner_organization_id.is_(None))
    if category:
        stmt = stmt.where(ProductCategory.code == category)
    rows = db.execute(
        stmt.order_by(ProductCategory.code, Manufacturer.name, Product.model, Product.id).limit(
            EXPORT_MAX_ROWS + 1
        )
    ).all()
    if len(rows) > EXPORT_MAX_ROWS:
        raise AppError(
            422,
            "export_too_large",
            f"More than {EXPORT_MAX_ROWS} products match. Export one category at a time.",
        )
    spec_keys = [f.key for f in fields_for(category)] if category else []
    header = [
        *template_columns(None),
        *spec_keys,
        "product_id",
        "scope",
        "lifecycle_status",
        "approved_version",
    ]
    out: list[list[Cell]] = []
    for p, code, man, v in rows:
        spec = v.specification if v is not None else {}
        out.append(
            [
                code,
                man,
                p.model,
                p.mpn,
                p.sku,
                p.gtin,
                p.hsn_code,
                p.country_of_origin,
                v.source_reference if v is not None else None,
                *[spec.get(k) for k in spec_keys],
                str(p.id),
                "global" if p.owner_organization_id is None else "organization",
                p.lifecycle_status,
                v.version_number if v is not None else None,
            ]
        )
    record(
        db,
        action="catalogue.exported",
        resource_type="catalogue",
        resource_id=None,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata={"rows": len(out), "category": category, "scope": scope},
    )
    db.commit()
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return csv_response(f"catalogue-{category or 'all'}-{stamp}.csv", header, out)
