"""Lead helpers shared by the signed-in API and the public enquiry form."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.audit import record
from app.db.models import Lead, LeadActivity, Membership, Organization
from app.leads.schemas import CLOSED_STAGES

# India has no daylight saving, so a fixed offset is exact; "today" means today in India.
IST = timezone(timedelta(hours=5, minutes=30))


def code(number: int) -> str:
    return f"LD-{number:04d}"


def end_of_today(now: datetime) -> datetime:
    local = now.astimezone(IST)
    return (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def phone_key(phone: str | None) -> str | None:
    """The last ten digits, so "+91 98765-43210" and "09876543210" match. None if too short."""
    digits = "".join(ch for ch in phone or "" if ch.isdigit())
    return digits[-10:] if len(digits) >= 6 else None


def phone_digits(col: Any) -> ColumnElement[str]:  # noqa: ANN401
    return func.right(func.regexp_replace(col, "[^0-9]", "", "g"), 10)


def next_number(db: Session, org: uuid.UUID) -> int:
    # Serialize numbering per organization; the unique constraint is the backstop.
    db.execute(select(Organization.id).where(Organization.id == org).with_for_update())
    return int(db.scalar(select(func.max(Lead.number)).where(Lead.organization_id == org)) or 0) + 1


def open_duplicate(
    db: Session,
    org: uuid.UUID,
    phone: str | None,
    email: str | None,
    exclude: uuid.UUID | None = None,
) -> Lead | None:
    """An open lead of this organization with the same phone number or email."""
    conds: list[ColumnElement[bool]] = []
    key = phone_key(phone)
    if key:
        conds.append(phone_digits(Lead.phone) == key)
    if email:
        conds.append(Lead.email == email)
    if not conds:
        return None
    stmt = select(Lead).where(
        Lead.organization_id == org, Lead.stage.not_in(CLOSED_STAGES), or_(*conds)
    )
    if exclude is not None:
        stmt = stmt.where(Lead.id != exclude)
    return db.scalars(stmt.order_by(Lead.number).limit(1)).first()


def is_member(db: Session, org: uuid.UUID, user_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(Membership.id).where(
                Membership.organization_id == org,
                Membership.user_id == user_id,
                Membership.status == "active",
            )
        )
        is not None
    )


def log(
    db: Session,
    lead: Lead,
    kind: str,
    actor: uuid.UUID | None,
    body: str | None = None,
    **details: object,
) -> None:
    db.add(
        LeadActivity(
            organization_id=lead.organization_id,
            lead_id=lead.id,
            kind=kind,
            body=body,
            details=dict(details),
            created_by=actor,
        )
    )


def audit(
    db: Session,
    org: uuid.UUID,
    actor: uuid.UUID | None,
    action: str,
    rid: uuid.UUID | None,
    **meta: object,
) -> None:
    record(
        db,
        action=action,
        resource_type="lead",
        resource_id=rid,
        organization_id=org,
        actor_user_id=actor,
        metadata=dict(meta),
    )


def set_stage(lead: Lead, stage: str, at: datetime, lost_reason: str | None = None) -> None:
    lead.stage = stage
    if stage in CLOSED_STAGES:
        lead.closed_at = lead.closed_at or at
        lead.next_follow_up_at = None
    else:
        lead.closed_at = None
    lead.lost_reason = lost_reason if stage == "lost" else None
