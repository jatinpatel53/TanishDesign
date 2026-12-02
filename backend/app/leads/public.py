"""The public enquiry form: /enquire/<form_key> on the web app posts here, no sign-in needed.

Every accepted enquiry gets the same answer, whether it made a lead, was added to an open lead
with the same phone number, or was dropped by the honeypot, so the form tells a visitor nothing
about a company's leads. Limits: 5 enquiries an hour from one address, 500 a day per company.
The visitor's address is kept only to apply that limit and is cleared after 30 days."""

import re
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.auth.deps import DbDep, client_ip
from app.auth.sessions import now
from app.db.models import Lead, LeadCapture, Organization
from app.leads import service
from app.leads.schemas import PublicEnquiryIn, PublicFormOut

router = APIRouter(prefix="/api/v1/public/lead-forms", tags=["leads"])

PER_IP_PER_HOUR = 5
PER_ORG_PER_DAY = 500
KEEP_IP_DAYS = 30
_KEY = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


class ReceivedOut(BaseModel):
    status: Literal["received"] = "received"


def _form(db: Session, key: str, *, lock: bool = False) -> tuple[LeadCapture, Organization]:
    if not _KEY.match(key):
        raise AppError(404, "not_found", "This enquiry form does not exist")
    stmt = (
        select(LeadCapture, Organization)
        .join(Organization, Organization.id == LeadCapture.organization_id)
        .where(
            LeadCapture.form_key == key,
            LeadCapture.enabled.is_(True),
            Organization.status == "active",
            Organization.kind == "company",
        )
    )
    row = db.execute(stmt.with_for_update(of=LeadCapture) if lock else stmt).first()
    if row is None:
        raise AppError(404, "not_found", "This enquiry form does not exist")
    return row[0], row[1]


@router.get("/{key}")
def get_form(key: str, db: DbDep) -> PublicFormOut:
    cap, org = _form(db, key)
    return PublicFormOut(organization_name=org.name, intro=cap.intro)


@router.post("/{key}", status_code=status.HTTP_202_ACCEPTED)
def submit(key: str, body: PublicEnquiryIn, request: Request, db: DbDep) -> ReceivedOut:
    cap, org = _form(db, key, lock=True)
    if body.website:  # a bot filled the hidden field
        return ReceivedOut()
    at = now()
    ip = client_ip(request)
    db.execute(
        update(Lead)
        .where(Lead.source_ip.is_not(None), Lead.created_at < at - timedelta(days=KEEP_IP_DAYS))
        .values(source_ip=None)
    )
    if ip is not None:
        recent = db.scalar(
            select(func.count())
            .select_from(Lead)
            .where(Lead.source_ip == ip, Lead.created_at > at - timedelta(hours=1))
        )
        if (recent or 0) >= PER_IP_PER_HOUR:
            raise AppError(429, "too_many_enquiries", "Too many enquiries. Please try later.")
    today = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(
            Lead.organization_id == org.id,
            Lead.source == "web_form",
            Lead.created_at > at - timedelta(days=1),
        )
    )
    if (today or 0) >= PER_ORG_PER_DAY:
        raise AppError(429, "too_many_enquiries", "Too many enquiries. Please try later.")

    existing = service.open_duplicate(db, org.id, body.phone, None)
    if existing is not None:
        service.log(db, existing, "enquired_again", None, body.message, via="web_form")
        db.commit()
        return ReceivedOut()

    assignee = cap.assign_to
    if assignee is not None and not service.is_member(db, org.id, assignee):
        assignee = None
    lead = Lead(
        organization_id=org.id,
        number=service.next_number(db, org.id),
        name=body.name,
        phone=body.phone,
        email=body.email,
        city=body.city,
        postal_code=body.postal_code,
        customer_type=body.customer_type,
        source="web_form",
        monthly_bill=body.monthly_bill,
        requirement=body.message,
        assigned_to=assignee,
        source_ip=ip,
    )
    db.add(lead)
    db.flush()
    service.log(db, lead, "created", None, None, via="web_form")
    service.audit(db, org.id, None, "lead.created", lead.id, source="web_form", number=lead.number)
    db.commit()
    return ReceivedOut()
