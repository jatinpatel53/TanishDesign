"""Everything a document shows, read once from frozen records: the released BOM with its price
snapshots and totals, the revision's design, the string check the BOM was released against, and
the company branding at the time of generation. Renderers only format this; they never query."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.boms import service as bom_svc
from app.crm.projects import code
from app.db.models import (
    BomHeader,
    CalculationRun,
    Customer,
    Organization,
    OrganizationBranding,
    Project,
    ProjectRevision,
    Site,
)
from app.design.analysis import analyse
from app.design.router import load_design
from app.design.schemas import DesignIn
from engine.rulesets import RULESETS


@dataclass(frozen=True)
class Brand:
    name: str
    primary: str
    accent: str
    email: str | None
    phone: str | None
    address: str | None
    logo: bytes | None = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "primary": self.primary,
            "accent": self.accent,
            "email": self.email,
            "phone": self.phone,
            "address": self.address,
            "logo": self.logo is not None,
        }


@dataclass(frozen=True)
class Line:
    position: int
    category: str
    description: str
    hsn: str | None
    quantity: Decimal
    unit: str
    version_number: int
    source: str
    reference: str | None
    currency: str
    unit_price: Decimal
    fx_rate: Decimal | None
    tax_included: bool
    tax_rate: Decimal
    unit_net: Decimal
    net: Decimal
    tax: Decimal
    gross: Decimal
    valid_to: datetime | None
    provenance: dict[str, Any]


@dataclass(frozen=True)
class Check:
    status: str
    ruleset: str
    review_state: str
    engine_version: str
    created_at: datetime
    outputs: dict[str, Any]
    conditions: dict[str, Any]


@dataclass(frozen=True)
class DocData:
    document_id: uuid.UUID
    brand: Brand
    project_code: str
    project_name: str
    customer_name: str | None
    customer_address: str | None
    site_name: str | None
    site_address: str | None
    revision_number: int
    revision_status: str
    bom_number: int
    released_at: datetime
    currency: str
    lines: list[Line]
    totals: dict[str, Any]
    design: DesignIn
    module_count: int
    capacity_kwp: float | None
    roof_area_m2: float
    check: Check | None
    assumptions: dict[str, Any] = field(default_factory=dict)


def _address(*parts: str | None) -> str | None:
    text = ", ".join(p.strip() for p in parts if p and p.strip())
    return text or None


def brand_for(db: Session, org_id: uuid.UUID, logo: bytes | None) -> Brand:
    org = db.get(Organization, org_id)
    b = db.get(OrganizationBranding, org_id)
    return Brand(
        name=(b.display_name if b and b.display_name else None) or (org.name if org else ""),
        primary=(b.primary_color if b and b.primary_color else "#0F766E"),
        accent=(b.accent_color if b and b.accent_color else "#F59E0B"),
        email=b.contact_email if b else None,
        phone=b.contact_phone if b else None,
        address=b.address if b else None,
        logo=logo,
    )


def gather(
    db: Session, doc_id: uuid.UUID, bom: BomHeader, r: ProjectRevision, brand: Brand
) -> DocData:
    p = db.get(Project, r.project_id)
    assert p is not None  # noqa: S101 - composite FKs guarantee it
    cust = db.get(Customer, p.customer_id) if p.customer_id else None
    site = db.get(Site, p.site_id) if p.site_id else None
    lines: list[Line] = []
    for v in bom_svc.load_lines(db, bom):
        pr = bom_svc.line_price(bom, v)
        snap = v.snapshot
        assert pr is not None and snap is not None  # noqa: S101 - released BOMs are fully priced
        lines.append(
            Line(
                position=v.line.position,
                category=v.line.category_code,
                description=v.line.description_snapshot,
                hsn=v.line.hsn_code_snapshot,
                quantity=v.line.quantity,
                unit=v.line.unit_code,
                version_number=v.version_number,
                source=pr.source_type,
                reference=pr.reference,
                currency=pr.currency_code,
                unit_price=pr.unit_price,
                fx_rate=pr.fx_rate,
                tax_included=pr.tax_included,
                tax_rate=snap.tax_rate_percent or Decimal(0),
                unit_net=pr.unit_net,
                net=pr.net,
                tax=pr.tax,
                gross=pr.gross,
                valid_to=pr.valid_to,
                provenance=v.line.provenance,
            )
        )
    design = load_design(r)
    a = analyse(design)
    check: Check | None = None
    if bom.calculation_run_id:
        run = db.scalar(select(CalculationRun).where(CalculationRun.id == bom.calculation_run_id))
        if run is not None:
            rs = RULESETS.get(run.method)
            check = Check(
                status=run.status,
                ruleset=f"{run.ruleset_id} {run.ruleset_version}",
                review_state=rs.review_state if rs else "unknown",
                engine_version=run.engine_version,
                created_at=run.created_at,
                outputs=run.output_snapshot,
                conditions=run.request.get("conditions", {}),
            )
    assert bom.released_at is not None  # noqa: S101 - only released BOMs get documents
    return DocData(
        document_id=doc_id,
        brand=brand,
        project_code=code(p.number),
        project_name=p.name,
        customer_name=cust.name if cust else None,
        customer_address=_address(
            cust.address_line1, cust.address_line2, cust.city, cust.region, cust.postal_code
        )
        if cust
        else None,
        site_name=site.name if site else None,
        site_address=_address(
            site.address_line1, site.address_line2, site.city, site.region, site.postal_code
        )
        if site
        else None,
        revision_number=r.revision_number,
        revision_status=r.status,
        bom_number=bom.bom_number,
        released_at=bom.released_at,
        currency=bom.currency_code,
        lines=lines,
        totals=bom.totals,
        design=design,
        module_count=a.module_count,
        capacity_kwp=a.capacity_kwp,
        roof_area_m2=a.roof_area_m2,
        check=check,
        assumptions=r.assumptions or {},
    )
