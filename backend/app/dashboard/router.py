"""Dashboard numbers for the active organization. Read-only counts; every member can see them."""

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app.auth.deps import DbDep
from app.auth.sessions import now
from app.db.models import (
    Customer,
    ImportJob,
    Membership,
    Product,
    Site,
    SpecVersion,
    Supplier,
    SupplierOffer,
)
from app.tenancy.context import TenantDep

router = APIRouter(prefix="/api/v1/organization", tags=["dashboard"])


class SummaryOut(BaseModel):
    members: int
    products: int
    approved_products: int
    versions_in_review: int
    suppliers: int
    current_prices: int
    imports_waiting: int
    customers: int
    sites: int


@router.get("/summary")
def summary(tenant: TenantDep, db: DbDep) -> SummaryOut:
    org = tenant.organization_id
    at = now()

    def count(stmt: object) -> int:
        return int(db.scalar(stmt) or 0)  # type: ignore[call-overload]

    return SummaryOut(
        members=count(
            select(func.count())
            .select_from(Membership)
            .where(Membership.organization_id == org, Membership.status == "active")
        ),
        products=count(
            select(func.count()).select_from(Product).where(Product.owner_organization_id == org)
        ),
        approved_products=count(
            select(func.count(func.distinct(SpecVersion.product_id)))
            .join(Product, Product.id == SpecVersion.product_id)
            .where(Product.owner_organization_id == org, SpecVersion.status == "approved")
        ),
        versions_in_review=count(
            select(func.count())
            .select_from(SpecVersion)
            .join(Product, Product.id == SpecVersion.product_id)
            .where(Product.owner_organization_id == org, SpecVersion.status == "in_review")
        ),
        suppliers=count(
            select(func.count())
            .select_from(Supplier)
            .where(Supplier.organization_id == org, Supplier.status == "active")
        ),
        current_prices=count(
            select(func.count())
            .select_from(SupplierOffer)
            .where(
                SupplierOffer.organization_id == org,
                SupplierOffer.valid_from <= at,
                or_(SupplierOffer.valid_to.is_(None), SupplierOffer.valid_to > at),
            )
        ),
        imports_waiting=count(
            select(func.count())
            .select_from(ImportJob)
            .where(ImportJob.organization_id == org, ImportJob.status == "previewed")
        ),
        customers=count(
            select(func.count())
            .select_from(Customer)
            .where(Customer.organization_id == org, Customer.status == "active")
        ),
        sites=count(
            select(func.count())
            .select_from(Site)
            .where(Site.organization_id == org, Site.status == "active")
        ),
    )
