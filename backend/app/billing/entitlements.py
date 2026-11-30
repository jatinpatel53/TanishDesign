"""Which limits apply to a company, how much it uses, and the server-side checks.

Rules (docs/BILLING.md):
- A company's limits come from its current subscription (trialing, active or past_due).
- With no current subscription, the default plan's limits apply (the free tier).
- If no default plan exists, billing is not set up and nothing is limited.
- A NULL limit means no limit.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.db.models import Document, Invitation, Membership, Plan, Project, Subscription

CURRENT = ("trialing", "active", "past_due")
OPEN_CHECKOUT = ("incomplete",)
ACTIVE_PROJECT_STATUSES = ("draft", "active", "on_hold")

LIMIT_LABEL = {
    "members": ("team member", "team members", " (including pending invitations)"),
    "active_projects": ("open project", "open projects", ""),
    "documents_per_month": ("document a month", "documents a month", ""),
}


@dataclass(frozen=True)
class Limits:
    members: int | None
    active_projects: int | None
    documents_per_month: int | None


@dataclass(frozen=True)
class Entitlement:
    plan: Plan | None
    subscription: Subscription | None
    source: str  # "subscription", "default_plan" or "unlimited"
    limits: Limits


def current_subscription(
    db: Session, org_id: uuid.UUID, *, lock: bool = False
) -> Subscription | None:
    q = select(Subscription).where(
        Subscription.organization_id == org_id, Subscription.status.in_(CURRENT)
    )
    if lock:
        q = q.with_for_update()
    return db.scalars(q).first()


def plan_of(db: Session, sub: Subscription) -> Plan:
    plan = db.get(Plan, sub.plan_id)
    if plan is None:  # pragma: no cover - foreign key guarantees it
        raise RuntimeError(f"subscription {sub.id} has no plan")
    return plan


def _limits(p: Plan) -> Limits:
    return Limits(p.max_members, p.max_active_projects, p.max_documents_per_month)


def entitlement(db: Session, org_id: uuid.UUID) -> Entitlement:
    sub = current_subscription(db, org_id)
    if sub is not None:
        plan = plan_of(db, sub)
        return Entitlement(plan, sub, "subscription", _limits(plan))
    default = db.scalars(select(Plan).where(Plan.is_default)).first()
    if default is not None:
        return Entitlement(default, None, "default_plan", _limits(default))
    return Entitlement(None, None, "unlimited", Limits(None, None, None))


def month_start(now: datetime | None = None) -> datetime:
    n = now or datetime.now(UTC)
    return n.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def usage(db: Session, org_id: uuid.UUID) -> dict[str, int]:
    now = datetime.now(UTC)
    members = db.scalar(
        select(func.count()).where(
            Membership.organization_id == org_id, Membership.status == "active"
        )
    )
    invites = db.scalar(
        select(func.count()).where(
            Invitation.organization_id == org_id,
            Invitation.status == "pending",
            Invitation.expires_at > now,
        )
    )
    projects = db.scalar(
        select(func.count()).where(
            Project.organization_id == org_id, Project.status.in_(ACTIVE_PROJECT_STATUSES)
        )
    )
    docs = db.scalar(
        select(func.count()).where(
            Document.organization_id == org_id, Document.created_at >= month_start(now)
        )
    )
    return {
        "members": int(members or 0) + int(invites or 0),
        "active_projects": int(projects or 0),
        "documents_per_month": int(docs or 0),
    }


def _label(limit: str, n: int) -> str:
    one, many, note = LIMIT_LABEL[limit]
    return (one if n == 1 else many) + note


def check(db: Session, org_id: uuid.UUID, limit: str, *, adding: int = 1) -> None:
    """Raise 402 plan_limit_reached if adding `adding` more would pass the plan's limit.

    Takes a row lock on the company so two requests cannot both squeeze under the limit.
    """
    from app.db.models import Organization

    db.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())
    ent = entitlement(db, org_id)
    allowed = getattr(ent.limits, limit)
    if allowed is None:
        return
    used = usage(db, org_id)[limit]
    if used + adding > allowed:
        plan = ent.plan.name if ent.plan else "current"
        raise AppError(
            402,
            "plan_limit_reached",
            f"The {plan} plan allows {allowed} {_label(limit, allowed)}. "
            "Choose a bigger plan on the Billing page, or free some up.",
            {
                "limit": limit,
                "allowed": allowed,
                "used": used,
                "plan": ent.plan.code if ent.plan else None,
            },
        )
