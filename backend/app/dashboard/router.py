"""Dashboard numbers for the active organization. Read-only counts; every member can see them."""

from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from app.auth.deps import DbDep
from app.auth.sessions import now
from app.crm.project_schemas import OPEN_PROJECT_STATUSES
from app.crm.schemas import Dec
from app.db.models import (
    Customer,
    ImportJob,
    Lead,
    Membership,
    Product,
    Project,
    ProjectRevision,
    Site,
    SpecVersion,
    Supplier,
    SupplierOffer,
)
from app.leads.schemas import OPEN_STAGES
from app.leads.service import end_of_today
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
    projects: int
    pipeline_kwp: Dec
    revisions_in_review: int
    leads_open: int
    lead_follow_ups_due: int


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
        projects=count(
            select(func.count())
            .select_from(Project)
            .where(Project.organization_id == org, Project.status.in_(OPEN_PROJECT_STATUSES))
        ),
        pipeline_kwp=Decimal(
            db.scalar(
                select(func.coalesce(func.sum(Project.target_capacity_kwp), 0)).where(
                    Project.organization_id == org, Project.status.in_(OPEN_PROJECT_STATUSES)
                )
            )
            or 0
        ),
        revisions_in_review=count(
            select(func.count())
            .select_from(ProjectRevision)
            .where(
                ProjectRevision.organization_id == org,
                ProjectRevision.status == "engineering_review",
            )
        ),
        leads_open=count(
            select(func.count())
            .select_from(Lead)
            .where(Lead.organization_id == org, Lead.stage.in_(OPEN_STAGES))
        ),
        lead_follow_ups_due=count(
            select(func.count())
            .select_from(Lead)
            .where(
                Lead.organization_id == org,
                Lead.stage.in_(OPEN_STAGES),
                Lead.next_follow_up_at < end_of_today(at),
            )
        ),
    )
