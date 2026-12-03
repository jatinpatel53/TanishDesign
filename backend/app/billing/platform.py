"""Platform admin controls: plans, companies' subscriptions, payment checks.

Only platform owners (platform_admins, role platform_owner, not revoked; granted from the command
line) can call these. Everyone else gets
404, so the endpoints do not reveal themselves.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import AuthDep, DbDep, SettingsDep
from app.auth.owner import is_platform_owner
from app.auth.sessions import AuthContext
from app.billing import entitlements, service
from app.billing.providers import ProviderUnavailable, get_provider
from app.billing.router import PlanOut, SubscriptionOut, plan_out, sub_out
from app.db.models import Membership, Organization, PaymentEvent, Plan, Subscription

router = APIRouter(prefix="/api/v1/platform", tags=["platform"])


def platform_admin(auth: AuthDep, db: DbDep, settings: SettingsDep) -> AuthContext:
    if not is_platform_owner(db, settings, auth.user):
        raise AppError(404, "not_found", "Not found")
    return auth


AdminDep = Annotated[AuthContext, Depends(platform_admin)]


@router.get("/me")
def me(admin: AdminDep) -> dict[str, bool]:
    return {"platform_admin": True}


Code = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")]
Limit = Annotated[int, Field(ge=1, le=1_000_000)]


class PlanIn(StrictIn):
    code: Code
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    price_amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    billing_interval: Literal["month", "year"]
    trial_days: int = Field(default=0, ge=0, le=90)
    max_members: Limit | None = None
    max_active_projects: Limit | None = None
    max_documents_per_month: Limit | None = None
    accounting_tier: Literal["none", "basic", "advanced"] = "basic"
    sort_order: int = Field(default=0, ge=0, le=1000)


class PlanPatch(StrictIn):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    price_amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency_code: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    billing_interval: Literal["month", "year"] | None = None
    trial_days: int | None = Field(default=None, ge=0, le=90)
    max_members: Limit | None = None
    max_active_projects: Limit | None = None
    max_documents_per_month: Limit | None = None
    # Not frozen: changing it changes what accounting every company on the plan gets.
    accounting_tier: Literal["none", "basic", "advanced"] | None = None
    sort_order: int | None = Field(default=None, ge=0, le=1000)
    status: Literal["active", "retired"] | None = None
    is_default: bool | None = None


FROZEN = (
    "price_amount",
    "currency_code",
    "billing_interval",
    "max_members",
    "max_active_projects",
    "max_documents_per_month",
)


@router.get("/plans")
def list_plans(admin: AdminDep, db: DbDep) -> list[PlanOut]:
    return [
        plan_out(p)
        for p in db.scalars(select(Plan).order_by(Plan.status, Plan.sort_order, Plan.code))
    ]


@router.post("/plans", status_code=201)
def create_plan(body: PlanIn, admin: AdminDep, db: DbDep) -> PlanOut:
    if db.scalar(select(Plan.id).where(Plan.code == body.code)) is not None:
        raise AppError(409, "plan_code_taken", "A plan with this code already exists")
    p = Plan(**body.model_dump())
    db.add(p)
    db.flush()
    record(
        db,
        action="billing.plan_created",
        resource_type="plan",
        resource_id=p.id,
        organization_id=None,
        actor_user_id=admin.user.id,
        metadata={"code": p.code},
    )
    db.commit()
    db.refresh(p)
    return plan_out(p)


@router.patch("/plans/{plan_id}")
def update_plan(plan_id: uuid.UUID, body: PlanPatch, admin: AdminDep, db: DbDep) -> PlanOut:
    p = db.scalars(select(Plan).where(Plan.id == plan_id).with_for_update()).first()
    if p is None:
        raise AppError(404, "plan_not_found", "Plan not found")
    changed = body.model_fields_set
    if p.status != "draft" and changed & set(FROZEN):
        raise AppError(
            409,
            "plan_frozen",
            "Price and limits are fixed once a plan is active. Make a new plan instead.",
        )
    for f in (
        "name",
        "price_amount",
        "currency_code",
        "billing_interval",
        "trial_days",
        "sort_order",
        "accounting_tier",
    ):
        if f in changed and getattr(body, f) is None:
            raise AppError(422, "invalid_value", f"{f} cannot be empty")
    if body.status == "active" and p.status == "retired":
        raise AppError(409, "plan_retired", "A retired plan cannot be made active again")
    if body.is_default and (body.status or p.status) != "active":
        raise AppError(422, "default_must_be_active", "Only an active plan can be the default")
    if body.status == "retired" and p.is_default and body.is_default is not False:
        raise AppError(
            409, "plan_is_default", "Choose another default plan before retiring this one"
        )
    if body.is_default:
        for other in db.scalars(
            select(Plan).where(Plan.is_default, Plan.id != p.id).with_for_update()
        ):
            other.is_default = False
        db.flush()
    for f in changed:
        setattr(p, f, getattr(body, f))
    try:
        db.flush()
    except IntegrityError as e:
        raise AppError(409, "plan_conflict", "The change conflicts with another plan") from e
    record(
        db,
        action="billing.plan_updated",
        resource_type="plan",
        resource_id=p.id,
        organization_id=None,
        actor_user_id=admin.user.id,
        metadata={"code": p.code, "fields": sorted(changed)},
    )
    db.commit()
    db.refresh(p)
    return plan_out(p)


class OrgRow(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    created_at: datetime
    members: int
    source: str
    plan_code: str | None
    subscription: SubscriptionOut | None
    usage: dict[str, int]


@router.get("/organizations")
def list_organizations(
    admin: AdminDep, db: DbDep, q: Annotated[str | None, Query(max_length=80)] = None
) -> list[OrgRow]:
    stmt = select(Organization).order_by(Organization.created_at.desc()).limit(200)
    if q:
        stmt = stmt.where(Organization.name.ilike(f"%{q.replace('%', '').replace('_', '')}%"))
    rows = []
    for o in db.scalars(stmt):
        ent = entitlements.entitlement(db, o.id)
        members = db.scalar(
            select(func.count()).where(
                Membership.organization_id == o.id, Membership.status == "active"
            )
        )
        rows.append(
            OrgRow(
                id=o.id,
                name=o.name,
                status=o.status,
                created_at=o.created_at,
                members=int(members or 0),
                source=ent.source,
                plan_code=ent.plan.code if ent.plan else None,
                subscription=sub_out(db, ent.subscription) if ent.subscription else None,
                usage=entitlements.usage(db, o.id),
            )
        )
    return rows


class GrantIn(StrictIn):
    plan_code: Code
    days: int = Field(ge=1, le=3660)
    note: str = Field(min_length=3, max_length=200)


@router.post("/organizations/{org_id}/subscription")
def grant(org_id: uuid.UUID, body: GrantIn, admin: AdminDep, db: DbDep) -> SubscriptionOut:
    """Give a company a plan without payment (pilot, partner, support). Replaces its current one."""
    if db.get(Organization, org_id) is None:
        raise AppError(404, "organization_not_found", "Company not found")
    plan = db.scalars(
        select(Plan).where(Plan.code == body.plan_code, Plan.status == "active")
    ).first()
    if plan is None:
        raise AppError(422, "plan_not_available", "That plan is not active")
    current = entitlements.current_subscription(db, org_id, lock=True)
    if current is not None:
        try:  # a paid plan being replaced must stop charging
            service.stop_at_provider(get_provider(), current, at_period_end=False)
        except ProviderUnavailable as e:
            raise service.unavailable(e) from e
        service._end(db, current, "cancelled", admin.user.id, "replaced_by_grant")
        db.flush()
    now = datetime.now(UTC)
    sub = Subscription(
        organization_id=org_id,
        plan_id=plan.id,
        status="active",
        current_period_start=now,
        current_period_end=now + timedelta(days=body.days),
        cancel_at_period_end=True,
        created_by=admin.user.id,
    )
    db.add(sub)
    db.flush()
    record(
        db,
        action="billing.subscription_granted",
        resource_type="subscription",
        resource_id=sub.id,
        organization_id=org_id,
        actor_user_id=admin.user.id,
        metadata={"plan": plan.code, "days": body.days, "note": body.note},
    )
    db.commit()
    return sub_out(db, sub)


class EventOut(BaseModel):
    id: uuid.UUID
    provider: str
    provider_event_id: str
    event_type: str
    organization_id: uuid.UUID | None
    received_at: datetime
    outcome: str | None
    error: str | None


@router.get("/payment-events")
def payment_events(admin: AdminDep, db: DbDep) -> list[EventOut]:
    return [
        EventOut.model_validate(e, from_attributes=True)
        for e in db.scalars(
            select(PaymentEvent).order_by(PaymentEvent.received_at.desc()).limit(100)
        )
    ]


class ReconcileOut(BaseModel):
    provider: str
    since: datetime
    ok: bool
    checked: int
    missing_locally: list[str]
    missing_at_provider: list[str]
    mismatched: list[dict[str, str]]


@router.get("/billing/reconcile")
def reconcile(
    admin: AdminDep, db: DbDep, days: Annotated[int, Query(ge=1, le=400)] = 35
) -> ReconcileOut:
    since = datetime.now(UTC) - timedelta(days=days)
    p = get_provider()
    r = service.reconcile(db, p, since)
    return ReconcileOut(
        provider=p.name,
        since=since,
        ok=r.ok,
        checked=r.checked,
        missing_locally=r.missing_locally,
        missing_at_provider=r.missing_at_provider,
        mismatched=r.mismatched,
    )
