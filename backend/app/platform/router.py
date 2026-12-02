"""Platform owner controls beyond billing: the overview, suspending companies, disabling
accounts, signing people out, and the platform-wide activity log.

Same gate as app.billing.platform: everyone but the platform owner gets 404.
Suspending a company or disabling an account takes effect on the next request, because
tenant context and sessions already check organization and user status.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, and_, distinct, func, or_, select
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.audit import record
from app.auth.deps import DbDep
from app.auth.sessions import AuthContext, revoke_all_for_user
from app.billing.platform import AdminDep
from app.db.models import (
    AuditEvent,
    Membership,
    Organization,
    Payment,
    PaymentEvent,
    PlatformAdmin,
    Subscription,
    User,
    UserSession,
)

router = APIRouter(prefix="/api/v1/platform", tags=["platform"])

CURRENT_SUB = ("trialing", "active", "past_due")


def _like(q: str) -> str:
    return f"%{q.replace('%', '').replace('_', '')}%"


# ------------------------------------------------------------------ overview


class Money(BaseModel):
    currency_code: str
    amount: str


class RecentCompany(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    created_at: datetime


class OverviewOut(BaseModel):
    companies_total: int
    companies_active: int
    companies_suspended: int
    companies_new_30d: int
    users_total: int
    users_active: int
    users_disabled: int
    users_new_30d: int
    users_seen_7d: int
    subscriptions_paying: int
    subscriptions_trial: int
    subscriptions_past_due: int
    subscriptions_granted: int
    collected_30d: list[Money]
    failed_payments_30d: int
    failed_payment_messages_7d: int
    recent_companies: list[RecentCompany]


def _count(db: Session, stmt: Select[Any]) -> int:
    return int(db.scalar(stmt) or 0)


@router.get("/overview")
def overview(admin: AdminDep, db: DbDep) -> OverviewOut:
    now = datetime.now(UTC)
    d30, d7 = now - timedelta(days=30), now - timedelta(days=7)

    org_status = dict(
        db.execute(
            select(Organization.status, func.count())
            .where(Organization.kind == "company")  # suppliers are counted on the Marketplace tab
            .group_by(Organization.status)
        ).all()
    )
    user_status = dict(db.execute(select(User.status, func.count()).group_by(User.status)).all())

    current = (
        select(Subscription.status, Subscription.provider.is_(None), func.count())
        .where(Subscription.status.in_(CURRENT_SUB), Subscription.ended_at.is_(None))
        .group_by(Subscription.status, Subscription.provider.is_(None))
    )
    paying = trial = past_due = granted = 0
    for st, is_grant, n in db.execute(current).all():
        if is_grant and st == "active":
            granted += n
        elif st == "active":
            paying += n
        elif st == "trialing":
            trial += n
        elif st == "past_due":
            past_due += n

    collected = db.execute(
        select(Payment.currency_code, func.sum(Payment.amount))
        .where(Payment.kind == "charge", Payment.status == "captured", Payment.paid_at >= d30)
        .group_by(Payment.currency_code)
        .order_by(Payment.currency_code)
    ).all()

    return OverviewOut(
        companies_total=sum(org_status.values()),
        companies_active=org_status.get("active", 0),
        companies_suspended=org_status.get("suspended", 0),
        companies_new_30d=_count(
            db,
            select(func.count()).where(
                Organization.created_at >= d30, Organization.kind == "company"
            ),
        ),
        users_total=sum(user_status.values()),
        users_active=user_status.get("active", 0),
        users_disabled=user_status.get("disabled", 0),
        users_new_30d=_count(db, select(func.count()).where(User.created_at >= d30)),
        users_seen_7d=_count(
            db,
            select(func.count(distinct(UserSession.user_id))).where(UserSession.last_seen_at >= d7),
        ),
        subscriptions_paying=paying,
        subscriptions_trial=trial,
        subscriptions_past_due=past_due,
        subscriptions_granted=granted,
        collected_30d=[Money(currency_code=c, amount=f"{a:.2f}") for c, a in collected],
        failed_payments_30d=_count(
            db,
            select(func.count()).where(Payment.status == "failed", Payment.created_at >= d30),
        ),
        failed_payment_messages_7d=_count(
            db,
            select(func.count()).where(
                PaymentEvent.outcome == "failed", PaymentEvent.received_at >= d7
            ),
        ),
        recent_companies=[
            RecentCompany(id=o.id, name=o.name, status=o.status, created_at=o.created_at)
            for o in db.scalars(
                select(Organization)
                .where(Organization.kind == "company")
                .order_by(Organization.created_at.desc())
                .limit(5)
            )
        ],
    )


# ------------------------------------------------------------------ companies


class StatusChange(StrictIn):
    reason: str = Field(min_length=3, max_length=200)


class OrgStatusIn(StatusChange):
    status: Literal["active", "suspended"]


class OrgStatusOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str


@router.patch("/organizations/{org_id}/status")
def set_organization_status(
    org_id: uuid.UUID, body: OrgStatusIn, admin: AdminDep, db: DbDep
) -> OrgStatusOut:
    org = db.scalars(
        select(Organization).where(Organization.id == org_id).with_for_update()
    ).first()
    if org is None:
        raise AppError(404, "organization_not_found", "Company not found")
    if org.status == "closed":
        raise AppError(409, "organization_closed", "A closed company cannot be changed")
    if org.status != body.status:
        org.status = body.status
        record(
            db,
            action="platform.organization_suspended"
            if body.status == "suspended"
            else "platform.organization_reactivated",
            resource_type="organization",
            resource_id=org.id,
            organization_id=org.id,
            actor_user_id=admin.user.id,
            metadata={"reason": body.reason},
            acting_as_platform=True,
        )
        db.commit()
    return OrgStatusOut(id=org.id, name=org.name, status=org.status)


# ------------------------------------------------------------------ users


class UserCompany(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    role: str


class UserRow(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    status: str
    created_at: datetime
    last_seen_at: datetime | None
    platform_owner: bool
    companies: list[UserCompany]


def _user_rows(db: Session, users: list[User]) -> list[UserRow]:
    ids = [u.id for u in users]
    if not ids:
        return []
    seen = dict(
        db.execute(
            select(UserSession.user_id, func.max(UserSession.last_seen_at))
            .where(UserSession.user_id.in_(ids))
            .group_by(UserSession.user_id)
        ).all()
    )
    owners = set(
        db.scalars(
            select(PlatformAdmin.user_id).where(
                PlatformAdmin.user_id.in_(ids),
                PlatformAdmin.role == "platform_owner",
                PlatformAdmin.revoked_at.is_(None),
            )
        )
    )
    companies: dict[uuid.UUID, list[UserCompany]] = {i: [] for i in ids}
    for uid, oid, name, role in db.execute(
        select(Membership.user_id, Organization.id, Organization.name, Membership.role)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(Membership.user_id.in_(ids), Membership.status == "active")
        .order_by(Organization.name)
    ):
        companies[uid].append(UserCompany(organization_id=oid, organization_name=name, role=role))
    return [
        UserRow(
            id=u.id,
            email=u.email,
            full_name=u.full_name,
            status=u.status,
            created_at=u.created_at,
            last_seen_at=seen.get(u.id),
            platform_owner=u.id in owners,
            companies=companies[u.id],
        )
        for u in users
    ]


@router.get("/users")
def list_users(
    admin: AdminDep,
    db: DbDep,
    q: Annotated[str | None, Query(max_length=120)] = None,
    status: Annotated[
        Literal["invited", "active", "disabled", "anonymized"] | None, Query()
    ] = None,
) -> list[UserRow]:
    stmt = select(User).order_by(User.created_at.desc()).limit(200)
    if q and q.strip():
        pat = _like(q.strip())
        stmt = stmt.where(or_(User.email.ilike(pat), User.full_name.ilike(pat)))
    if status:
        stmt = stmt.where(User.status == status)
    return _user_rows(db, list(db.scalars(stmt)))


class UserStatusIn(StatusChange):
    status: Literal["active", "disabled"]


def _target_user(db: Session, admin: AuthContext, user_id: uuid.UUID) -> User:
    user = db.scalars(select(User).where(User.id == user_id).with_for_update()).first()
    if user is None:
        raise AppError(404, "user_not_found", "User not found")
    if user.id == admin.user.id:
        raise AppError(409, "cannot_change_self", "You cannot change your own account here")
    return user


@router.patch("/users/{user_id}/status")
def set_user_status(user_id: uuid.UUID, body: UserStatusIn, admin: AdminDep, db: DbDep) -> UserRow:
    user = _target_user(db, admin, user_id)
    if user.status not in ("active", "disabled"):
        raise AppError(
            409, "user_status_locked", f"An {user.status} account cannot be enabled or disabled"
        )
    if user.status != body.status:
        user.status = body.status
        disabling = body.status == "disabled"
        if disabling:
            revoke_all_for_user(db, user.id)
        record(
            db,
            action="platform.user_disabled" if disabling else "platform.user_enabled",
            resource_type="user",
            resource_id=user.id,
            organization_id=None,
            actor_user_id=admin.user.id,
            metadata={"reason": body.reason},
            acting_as_platform=True,
        )
        db.commit()
    return _user_rows(db, [user])[0]


class SignedOutOut(BaseModel):
    sessions_ended: int


@router.post("/users/{user_id}/sign-out")
def sign_out_user(user_id: uuid.UUID, admin: AdminDep, db: DbDep) -> SignedOutOut:
    user = _target_user(db, admin, user_id)
    open_sessions = _count(
        db,
        select(func.count()).where(
            UserSession.user_id == user.id, UserSession.revoked_at.is_(None)
        ),
    )
    revoke_all_for_user(db, user.id)
    record(
        db,
        action="platform.user_signed_out",
        resource_type="user",
        resource_id=user.id,
        organization_id=None,
        actor_user_id=admin.user.id,
        metadata={"sessions": open_sessions},
        acting_as_platform=True,
    )
    db.commit()
    return SignedOutOut(sessions_ended=open_sessions)


# ------------------------------------------------------------------ activity


class ActivityActor(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: str


class ActivityRow(BaseModel):
    id: uuid.UUID
    created_at: datetime
    action: str
    resource_type: str
    resource_id: uuid.UUID | None
    organization_id: uuid.UUID | None
    organization_name: str | None
    actor: ActivityActor | None
    acting_as_platform: bool
    metadata: dict[str, object]


class ActivityPage(BaseModel):
    items: list[ActivityRow]
    next_cursor: str | None


def _parse_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, _, eid = cursor.partition("|")
        return datetime.fromisoformat(at), uuid.UUID(eid)
    except ValueError as e:
        raise AppError(422, "invalid_cursor", "Invalid cursor") from e


@router.get("/activity")
def activity(
    admin: AdminDep,
    db: DbDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=100)] = None,
    action: Annotated[str | None, Query(max_length=60, pattern=r"^[a-z_.]+$")] = None,
    organization_id: uuid.UUID | None = None,
) -> ActivityPage:
    """Every company's audit events, newest first. `action` matches a prefix such as `platform.`.
    Pass `next_cursor` back as `cursor` for the next page."""
    stmt = (
        select(AuditEvent, Organization.name, User)
        .outerjoin(Organization, Organization.id == AuditEvent.organization_id)
        .outerjoin(User, User.id == AuditEvent.actor_user_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(limit + 1)
    )
    if cursor:
        at, eid = _parse_cursor(cursor)
        stmt = stmt.where(
            or_(
                AuditEvent.created_at < at,
                and_(AuditEvent.created_at == at, AuditEvent.id < eid),
            )
        )
    if action:
        stmt = stmt.where(AuditEvent.action.startswith(action, autoescape=True))
    if organization_id is not None:
        stmt = stmt.where(AuditEvent.organization_id == organization_id)
    rows = db.execute(stmt).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return ActivityPage(
        items=[
            ActivityRow(
                id=e.id,
                created_at=e.created_at,
                action=e.action,
                resource_type=e.resource_type,
                resource_id=e.resource_id,
                organization_id=e.organization_id,
                organization_name=org_name,
                actor=ActivityActor(user_id=u.id, email=u.email, full_name=u.full_name)
                if u is not None
                else None,
                acting_as_platform=e.acting_as_platform,
                metadata=e.metadata_,
            )
            for e, org_name, u in rows
        ],
        next_cursor=f"{rows[-1][0].created_at.isoformat()}|{rows[-1][0].id}" if more else None,
    )
