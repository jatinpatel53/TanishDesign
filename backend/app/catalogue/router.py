"""Catalogue API. Tenants see their own records plus approved global records; they can only
change their own. Technical data changes only through versions:
draft -> in_review -> approved (the previous approved version is retired), and a returned
review goes back to draft. Approved and retired versions are frozen by the database."""

import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.api.pagination import decode_cursor, encode_cursor
from app.audit import record
from app.auth.deps import DbDep
from app.auth.sessions import now
from app.catalogue.normalize import normalize_mpn, normalize_name
from app.catalogue.schemas import (
    CategoryOut,
    ManufacturerIn,
    ManufacturerOut,
    ProductDetailOut,
    ProductIn,
    ProductOut,
    ProductPageOut,
    ProductPatch,
    ReviewItemOut,
    ReviewNoteIn,
    SpecFieldOut,
    VersionOut,
    VersionPatch,
    VersionSummary,
)
from app.catalogue.specs import fields_for, missing_required, validate_spec
from app.db.models import Manufacturer, Product, ProductCategory, SpecVersion, StoredFile
from app.tenancy.context import TenantContext, TenantDep, require_role

router = APIRouter(prefix="/api/v1/catalogue", tags=["catalogue"])

EDITORS = ("owner", "admin", "catalogue_editor")
APPROVERS = ("owner", "admin", "catalogue_approver")
EditorDep = Annotated[TenantContext, Depends(require_role(*EDITORS))]
ApproverDep = Annotated[TenantContext, Depends(require_role(*APPROVERS))]
VISIBLE_GLOBAL = ("active", "discontinued")
OPEN = ("draft", "in_review")


# ---------------------------------------------------------------- helpers
def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _visible(org_id: uuid.UUID) -> ColumnElement[bool]:
    return or_(
        Product.owner_organization_id == org_id,
        and_(
            Product.owner_organization_id.is_(None),
            Product.lifecycle_status.in_(VISIBLE_GLOBAL),
        ),
    )


def _manufacturer_out(m: Manufacturer) -> ManufacturerOut:
    return ManufacturerOut(
        id=m.id,
        name=m.name,
        website_url=m.website_url,
        country_code=m.country_code,
        scope="global" if m.owner_organization_id is None else "organization",
    )


def _version_out(v: SpecVersion, category_code: str) -> VersionOut:
    return VersionOut(
        id=v.id,
        version_number=v.version_number,
        status=v.status,
        specification=v.specification,
        missing_required=missing_required(category_code, v.specification),
        source_reference=v.source_reference,
        datasheet_file_id=v.datasheet_file_id,
        effective_from=v.effective_from,
        effective_to=v.effective_to,
        created_by=v.created_by,
        last_edited_by=v.last_edited_by,
        submitted_by=v.submitted_by,
        submitted_at=v.submitted_at,
        approved_by=v.approved_by,
        approved_at=v.approved_at,
        review_note=v.review_note,
        created_at=v.created_at,
    )


def _summaries(
    db: Session, product_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[VersionSummary | None, VersionSummary | None]]:
    out: dict[uuid.UUID, tuple[VersionSummary | None, VersionSummary | None]] = {
        pid: (None, None) for pid in product_ids
    }
    if not product_ids:
        return out
    rows = db.execute(
        select(
            SpecVersion.product_id, SpecVersion.id, SpecVersion.version_number, SpecVersion.status
        ).where(
            SpecVersion.product_id.in_(product_ids), SpecVersion.status.in_(("approved", *OPEN))
        )
    ).all()
    for pid, vid, num, st in rows:
        cur, open_ = out[pid]
        summary = VersionSummary(id=vid, version_number=num, status=st)
        out[pid] = (summary, open_) if st == "approved" else (cur, summary)
    return out


def _product_out(
    p: Product,
    cat: ProductCategory,
    m: Manufacturer | None,
    summ: tuple[VersionSummary | None, VersionSummary | None],
) -> ProductOut:
    global_ = p.owner_organization_id is None
    return ProductOut(
        id=p.id,
        scope="global" if global_ else "organization",
        category_code=cat.code,
        category_name=cat.name,
        manufacturer=_manufacturer_out(m) if m else None,
        model=p.model,
        mpn=p.mpn,
        sku=p.sku,
        gtin=p.gtin,
        hsn_code=p.hsn_code,
        country_of_origin=p.country_of_origin,
        lifecycle_status=p.lifecycle_status,
        current_version=summ[0],
        open_version=None if global_ else summ[1],  # tenants never see global drafts
        created_at=p.created_at,
    )


def _load(
    db: Session, tenant: TenantContext, product_id: uuid.UUID
) -> tuple[Product, ProductCategory, Manufacturer | None]:
    row = db.execute(
        select(Product, ProductCategory, Manufacturer)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .where(Product.id == product_id, _visible(tenant.organization_id))
    ).first()
    if row is None:
        raise AppError(404, "not_found", "Product not found")
    return row[0], row[1], row[2]


def _load_own(
    db: Session, tenant: TenantContext, product_id: uuid.UUID
) -> tuple[Product, ProductCategory, Manufacturer | None]:
    p, cat, m = _load(db, tenant, product_id)
    if p.owner_organization_id != tenant.organization_id:
        raise AppError(403, "global_read_only", "Global catalogue records cannot be changed")
    # Serialise workflow changes on one product (version numbers, the one-open-draft rule).
    db.execute(select(Product.id).where(Product.id == p.id).with_for_update())
    return p, cat, m


def _version(db: Session, product: Product, version_id: uuid.UUID) -> SpecVersion:
    v = db.scalar(
        select(SpecVersion).where(
            SpecVersion.id == version_id, SpecVersion.product_id == product.id
        )
    )
    if v is None:
        raise AppError(404, "not_found", "Version not found")
    return v


def _manufacturer_visible(db: Session, tenant: TenantContext, mid: uuid.UUID) -> Manufacturer:
    m = db.scalar(
        select(Manufacturer).where(
            Manufacturer.id == mid,
            or_(
                Manufacturer.owner_organization_id == tenant.organization_id,
                Manufacturer.owner_organization_id.is_(None),
            ),
        )
    )
    if m is None:
        raise AppError(422, "unknown_manufacturer", "Manufacturer not found")
    return m


def _check_duplicates(
    db: Session,
    tenant: TenantContext,
    manufacturer_id: uuid.UUID | None,
    mpn_norm: str | None,
    sku: str | None,
    exclude: uuid.UUID | None = None,
) -> None:
    base = select(Product.id).where(Product.owner_organization_id == tenant.organization_id)
    if exclude is not None:
        base = base.where(Product.id != exclude)
    if mpn_norm is not None:
        dup = db.scalar(
            base.where(
                Product.manufacturer_id == manufacturer_id, Product.normalized_mpn == mpn_norm
            )
        )
        if dup is not None:
            raise AppError(
                409,
                "duplicate_product",
                "A product with this manufacturer and part number already exists",
                {"existing_product_id": str(dup)},
            )
    if sku is not None:
        dup = db.scalar(base.where(Product.sku == sku))
        if dup is not None:
            raise AppError(
                409, "duplicate_sku", "This SKU is already used", {"existing_product_id": str(dup)}
            )


def _audit(
    db: Session, tenant: TenantContext, action: str, rtype: str, rid: uuid.UUID, **meta: object
) -> None:
    record(
        db,
        action=action,
        resource_type=rtype,
        resource_id=rid,
        organization_id=tenant.organization_id,
        actor_user_id=tenant.user_id,
        metadata=dict(meta),
    )


def _detail(db: Session, tenant: TenantContext, product_id: uuid.UUID) -> ProductDetailOut:
    p, cat, m = _load(db, tenant, product_id)
    q = select(SpecVersion).where(SpecVersion.product_id == p.id)
    if p.owner_organization_id is None:
        q = q.where(SpecVersion.status.in_(("approved", "retired")))
    versions = db.scalars(q.order_by(SpecVersion.version_number.desc())).all()
    base = _product_out(p, cat, m, _summaries(db, [p.id])[p.id])
    return ProductDetailOut(
        **base.model_dump(), versions=[_version_out(v, cat.code) for v in versions]
    )


# ---------------------------------------------------------------- categories & manufacturers
@router.get("/categories")
def list_categories(tenant: TenantDep, db: DbDep) -> list[CategoryOut]:
    cats = db.scalars(
        select(ProductCategory)
        .where(ProductCategory.is_active.is_(True))
        .order_by(ProductCategory.name)
    ).all()
    return [
        CategoryOut(
            code=c.code,
            name=c.name,
            fields=[
                SpecFieldOut(
                    key=f.key,
                    label=f.label,
                    type=f.type,
                    unit=f.unit,
                    min=f.min,
                    max=f.max,
                    required=f.required,
                    choices=list(f.choices),
                )
                for f in fields_for(c.code)
            ],
        )
        for c in cats
    ]


@router.get("/manufacturers")
def list_manufacturers(
    tenant: TenantDep, db: DbDep, q: Annotated[str | None, Query(max_length=100)] = None
) -> list[ManufacturerOut]:
    stmt = select(Manufacturer).where(
        Manufacturer.status == "active",
        or_(
            Manufacturer.owner_organization_id == tenant.organization_id,
            Manufacturer.owner_organization_id.is_(None),
        ),
    )
    if q:
        stmt = stmt.where(Manufacturer.name.ilike(_like(q), escape="\\"))
    return [_manufacturer_out(m) for m in db.scalars(stmt.order_by(Manufacturer.name).limit(200))]


@router.post("/manufacturers", status_code=status.HTTP_201_CREATED)
def create_manufacturer(body: ManufacturerIn, tenant: EditorDep, db: DbDep) -> ManufacturerOut:
    norm = normalize_name(body.name)
    existing = db.scalar(
        select(Manufacturer.id).where(
            Manufacturer.normalized_name == norm,
            or_(
                Manufacturer.owner_organization_id == tenant.organization_id,
                Manufacturer.owner_organization_id.is_(None),
            ),
        )
    )
    if existing is not None:
        raise AppError(
            409,
            "duplicate_manufacturer",
            "This manufacturer already exists",
            {"existing_manufacturer_id": str(existing)},
        )
    m = Manufacturer(
        name=body.name,
        normalized_name=norm,
        website_url=body.website_url,
        country_code=body.country_code,
        owner_organization_id=tenant.organization_id,
    )
    db.add(m)
    db.flush()
    _audit(db, tenant, "catalogue.manufacturer_created", "manufacturer", m.id, name=m.name)
    db.commit()
    return _manufacturer_out(m)


# ---------------------------------------------------------------- products
@router.get("/products")
def list_products(
    tenant: TenantDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=100)] = None,
    category: str | None = None,
    manufacturer_id: uuid.UUID | None = None,
    scope: Literal["all", "organization", "global"] = "all",
    lifecycle_status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> ProductPageOut:
    stmt = (
        select(Product, ProductCategory, Manufacturer)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .where(_visible(tenant.organization_id))
    )
    if scope == "organization":
        stmt = stmt.where(Product.owner_organization_id == tenant.organization_id)
    elif scope == "global":
        stmt = stmt.where(Product.owner_organization_id.is_(None))
    if category:
        stmt = stmt.where(ProductCategory.code == category)
    if manufacturer_id:
        stmt = stmt.where(Product.manufacturer_id == manufacturer_id)
    if lifecycle_status:
        stmt = stmt.where(Product.lifecycle_status == lifecycle_status)
    if q:
        pattern = _like(q)
        conds = [
            Product.model.ilike(pattern, escape="\\"),
            Manufacturer.name.ilike(pattern, escape="\\"),
            Product.sku.ilike(pattern, escape="\\"),
        ]
        if norm := normalize_mpn(q):
            conds.append(Product.normalized_mpn.like(_like(norm), escape="\\"))
        stmt = stmt.where(or_(*conds))
    if cursor:
        ts, pid = decode_cursor(cursor)
        stmt = stmt.where(
            or_(Product.created_at < ts, and_(Product.created_at == ts, Product.id < pid))
        )
    rows = db.execute(
        stmt.order_by(Product.created_at.desc(), Product.id.desc()).limit(limit + 1)
    ).all()
    page = rows[:limit]
    summ = _summaries(db, [r[0].id for r in page])
    items = [_product_out(p, c, m, summ[p.id]) for p, c, m in page]
    nxt = encode_cursor(page[-1][0].created_at, page[-1][0].id) if len(rows) > limit else None
    return ProductPageOut(items=items, next_cursor=nxt)


@router.post("/products", status_code=status.HTTP_201_CREATED)
def create_product(body: ProductIn, tenant: EditorDep, db: DbDep) -> ProductDetailOut:
    cat = db.scalar(
        select(ProductCategory).where(
            ProductCategory.code == body.category_code, ProductCategory.is_active.is_(True)
        )
    )
    if cat is None:
        raise AppError(422, "unknown_category", "Unknown product category")
    if body.manufacturer_id is not None:
        _manufacturer_visible(db, tenant, body.manufacturer_id)
    if body.mpn is not None and body.manufacturer_id is None:
        raise AppError(422, "manufacturer_required", "A part number needs a manufacturer")
    mpn_norm = normalize_mpn(body.mpn) if body.mpn else None
    if body.mpn is not None and not mpn_norm:
        raise AppError(422, "invalid_mpn", "The part number must contain letters or digits")
    _check_duplicates(db, tenant, body.manufacturer_id, mpn_norm, body.sku)

    p = Product(
        category_id=cat.id,
        manufacturer_id=body.manufacturer_id,
        model=body.model,
        mpn=body.mpn,
        normalized_mpn=mpn_norm,
        sku=body.sku,
        gtin=body.gtin,
        hsn_code=body.hsn_code,
        country_of_origin=body.country_of_origin,
        owner_organization_id=tenant.organization_id,
    )
    db.add(p)
    try:
        db.flush()
    except IntegrityError as exc:  # a concurrent insert won the race
        db.rollback()
        raise AppError(409, "duplicate_product", "This product already exists") from exc
    v = SpecVersion(
        product_id=p.id,
        version_number=1,
        specification={},
        created_by=tenant.user_id,
        last_edited_by=tenant.user_id,
    )
    db.add(v)
    db.flush()
    _audit(db, tenant, "product.created", "product", p.id, model=p.model, category=cat.code)
    db.commit()
    return _detail(db, tenant, p.id)


@router.get("/products/{product_id}")
def get_product(product_id: uuid.UUID, tenant: TenantDep, db: DbDep) -> ProductDetailOut:
    return _detail(db, tenant, product_id)


@router.patch("/products/{product_id}")
def update_product(
    product_id: uuid.UUID, body: ProductPatch, tenant: EditorDep, db: DbDep
) -> ProductDetailOut:
    p, _, _ = _load_own(db, tenant, product_id)
    changed = body.model_fields_set
    if not changed:
        return _detail(db, tenant, p.id)
    released = db.scalar(
        select(func.count())
        .select_from(SpecVersion)
        .where(SpecVersion.product_id == p.id, SpecVersion.status.in_(("approved", "retired")))
    )
    if released and changed & {"manufacturer_id", "mpn"}:
        raise AppError(
            409,
            "identity_locked",
            "Manufacturer and part number cannot change after a version is approved",
        )
    if "model" in changed and not (body.model or "").strip():
        raise AppError(422, "invalid_model", "The model name is required")
    manufacturer_id = body.manufacturer_id if "manufacturer_id" in changed else p.manufacturer_id
    mpn = body.mpn if "mpn" in changed else p.mpn
    if "manufacturer_id" in changed and manufacturer_id is not None:
        _manufacturer_visible(db, tenant, manufacturer_id)
    if mpn is not None and manufacturer_id is None:
        raise AppError(422, "manufacturer_required", "A part number needs a manufacturer")
    mpn_norm = normalize_mpn(mpn) if mpn else None
    sku = body.sku if "sku" in changed else p.sku
    _check_duplicates(db, tenant, manufacturer_id, mpn_norm, sku, exclude=p.id)

    p.manufacturer_id = manufacturer_id
    p.mpn = mpn
    p.normalized_mpn = mpn_norm
    p.sku = sku
    if "model" in changed and body.model:
        p.model = body.model.strip()
    for name in ("gtin", "hsn_code", "country_of_origin"):
        if name in changed:
            setattr(p, name, getattr(body, name))
    _audit(db, tenant, "product.updated", "product", p.id, fields=sorted(changed))
    db.commit()
    return _detail(db, tenant, p.id)


# ---------------------------------------------------------------- versions
@router.post("/products/{product_id}/versions", status_code=status.HTTP_201_CREATED)
def new_version(product_id: uuid.UUID, tenant: EditorDep, db: DbDep) -> ProductDetailOut:
    p, _, _ = _load_own(db, tenant, product_id)
    versions = db.scalars(
        select(SpecVersion)
        .where(SpecVersion.product_id == p.id)
        .order_by(SpecVersion.version_number.desc())
    ).all()
    if any(v.status in OPEN for v in versions):
        raise AppError(409, "open_version_exists", "Finish or return the open version first")
    base = next((v for v in versions if v.status == "approved"), versions[0] if versions else None)
    v = SpecVersion(
        product_id=p.id,
        version_number=(versions[0].version_number + 1) if versions else 1,
        specification=dict(base.specification) if base else {},
        source_reference=base.source_reference if base else None,
        datasheet_file_id=base.datasheet_file_id if base else None,
        created_by=tenant.user_id,
        last_edited_by=tenant.user_id,
    )
    db.add(v)
    db.flush()
    _audit(
        db,
        tenant,
        "spec_version.created",
        "spec_version",
        v.id,
        product_id=str(p.id),
        version=v.version_number,
    )
    db.commit()
    return _detail(db, tenant, p.id)


@router.patch("/products/{product_id}/versions/{version_id}")
def edit_version(
    product_id: uuid.UUID,
    version_id: uuid.UUID,
    body: VersionPatch,
    tenant: EditorDep,
    db: DbDep,
) -> ProductDetailOut:
    p, cat, _ = _load_own(db, tenant, product_id)
    v = _version(db, p, version_id)
    if v.status != "draft":
        raise AppError(409, "version_not_editable", f"A {v.status} version cannot be edited")
    changed = body.model_fields_set
    if "specification" in changed:
        clean, errors = validate_spec(cat.code, body.specification or {})
        if errors:
            raise AppError(422, "invalid_specification", "; ".join(errors), errors)
        v.specification = clean
    if "source_reference" in changed:
        v.source_reference = (body.source_reference or "").strip() or None
    if "datasheet_file_id" in changed:
        if body.datasheet_file_id is not None:
            f = db.scalar(
                select(StoredFile).where(
                    StoredFile.id == body.datasheet_file_id,
                    StoredFile.organization_id == tenant.organization_id,
                    StoredFile.purpose == "datasheet",
                    StoredFile.status == "ready",
                )
            )
            if f is None:
                raise AppError(422, "invalid_datasheet", "Datasheet file not found or not ready")
        v.datasheet_file_id = body.datasheet_file_id
    if "effective_from" in changed:
        v.effective_from = body.effective_from
    v.last_edited_by = tenant.user_id
    _audit(
        db,
        tenant,
        "spec_version.updated",
        "spec_version",
        v.id,
        product_id=str(p.id),
        fields=sorted(changed),
    )
    db.commit()
    return _detail(db, tenant, p.id)


@router.post("/products/{product_id}/versions/{version_id}/submit")
def submit_version(
    product_id: uuid.UUID, version_id: uuid.UUID, tenant: EditorDep, db: DbDep
) -> ProductDetailOut:
    p, cat, _ = _load_own(db, tenant, product_id)
    v = _version(db, p, version_id)
    if v.status != "draft":
        raise AppError(409, "invalid_transition", f"A {v.status} version cannot be submitted")
    missing = missing_required(cat.code, v.specification)
    if missing:
        raise AppError(
            422, "specification_incomplete", "Fill in the required fields first", missing
        )
    if not v.source_reference:
        raise AppError(
            422, "source_required", "Add the source of this data (datasheet, test report, etc.)"
        )
    v.status = "in_review"
    v.submitted_by = tenant.user_id
    v.submitted_at = now()
    v.review_note = None
    _audit(
        db,
        tenant,
        "spec_version.submitted",
        "spec_version",
        v.id,
        product_id=str(p.id),
        version=v.version_number,
    )
    db.commit()
    return _detail(db, tenant, p.id)


@router.post("/products/{product_id}/versions/{version_id}/return")
def return_version(
    product_id: uuid.UUID,
    version_id: uuid.UUID,
    body: ReviewNoteIn,
    tenant: ApproverDep,
    db: DbDep,
) -> ProductDetailOut:
    p, _, _ = _load_own(db, tenant, product_id)
    v = _version(db, p, version_id)
    if v.status != "in_review":
        raise AppError(409, "invalid_transition", f"A {v.status} version cannot be returned")
    note = (body.note or "").strip()
    if not note:
        raise AppError(422, "note_required", "Say what needs to change")
    v.status = "draft"
    v.review_note = note
    _audit(
        db,
        tenant,
        "spec_version.returned",
        "spec_version",
        v.id,
        product_id=str(p.id),
        version=v.version_number,
    )
    db.commit()
    return _detail(db, tenant, p.id)


@router.post("/products/{product_id}/versions/{version_id}/approve")
def approve_version(
    product_id: uuid.UUID,
    version_id: uuid.UUID,
    body: ReviewNoteIn,
    tenant: ApproverDep,
    db: DbDep,
) -> ProductDetailOut:
    p, _, _ = _load_own(db, tenant, product_id)
    v = _version(db, p, version_id)
    if v.status != "in_review":
        raise AppError(409, "invalid_transition", f"A {v.status} version cannot be approved")
    if tenant.user_id in {v.created_by, v.last_edited_by, v.submitted_by}:
        raise AppError(
            403,
            "separation_of_duties",
            "Someone who created, edited or submitted this version cannot approve it",
        )
    today = date.today()
    previous = db.scalar(
        select(SpecVersion).where(SpecVersion.product_id == p.id, SpecVersion.status == "approved")
    )
    if previous is not None:
        previous.status = "retired"
        previous.effective_to = today
        db.flush()  # frees the one-approved-version slot before the new approval
        _audit(
            db,
            tenant,
            "spec_version.retired",
            "spec_version",
            previous.id,
            product_id=str(p.id),
            version=previous.version_number,
        )
    v.status = "approved"
    v.approved_by = tenant.user_id
    v.approved_at = now()
    v.effective_from = v.effective_from or today
    v.review_note = (body.note or "").strip() or None
    if p.lifecycle_status == "draft":
        p.lifecycle_status = "active"
    _audit(
        db,
        tenant,
        "spec_version.approved",
        "spec_version",
        v.id,
        product_id=str(p.id),
        version=v.version_number,
    )
    db.commit()
    return _detail(db, tenant, p.id)


@router.get("/review-queue")
def review_queue(tenant: ApproverDep, db: DbDep) -> list[ReviewItemOut]:
    rows = db.execute(
        select(SpecVersion, Product, ProductCategory, Manufacturer)
        .join(Product, Product.id == SpecVersion.product_id)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Manufacturer, Manufacturer.id == Product.manufacturer_id)
        .where(
            Product.owner_organization_id == tenant.organization_id,
            SpecVersion.status == "in_review",
        )
        .order_by(SpecVersion.submitted_at)
    ).all()
    summ = _summaries(db, [r[1].id for r in rows])
    return [
        ReviewItemOut(product=_product_out(p, c, m, summ[p.id]), version=_version_out(v, c.code))
        for v, p, c, m in rows
    ]
