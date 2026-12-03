"""Billing for a company, and the payment provider's webhook."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.accounting import platform_books
from app.api.errors import AppError
from app.api.schemas import StrictIn
from app.auth.deps import DbDep, SettingsDep
from app.billing import entitlements, service
from app.billing.providers import ProviderPayment, TestProvider, WebhookRejected, get_provider
from app.db.models import Payment, Plan, Subscription
from app.tenancy.context import ManagerDep, TenantDep

router = APIRouter(tags=["billing"])
MAX_WEBHOOK_BYTES = 256 * 1024


class PlanOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    description: str | None
    status: str
    currency_code: str
    price_amount: Decimal
    billing_interval: str
    trial_days: int
    max_members: int | None
    max_active_projects: int | None
    max_documents_per_month: int | None
    accounting_tier: str
    is_default: bool
    sort_order: int


class SubscriptionOut(BaseModel):
    id: uuid.UUID
    plan_code: str
    plan_name: str
    status: str
    provider: str | None
    current_period_start: datetime
    current_period_end: datetime
    cancel_at_period_end: bool
    ended_at: datetime | None
    lock_version: int
    created_at: datetime


class PaymentOut(BaseModel):
    id: uuid.UUID
    provider: str
    provider_payment_id: str
    kind: str
    status: str
    amount: Decimal
    currency_code: str
    period_start: datetime | None
    period_end: datetime | None
    failure_reason: str | None
    paid_at: datetime | None
    created_at: datetime


class LimitOut(BaseModel):
    allowed: int | None
    used: int


class BillingOut(BaseModel):
    source: str
    plan: PlanOut | None
    subscription: SubscriptionOut | None
    open_checkout: SubscriptionOut | None
    limits: dict[str, LimitOut]
    plans: list[PlanOut]
    payments: list[PaymentOut] | None
    provider: str
    test_mode: bool
    trial_available: bool


def plan_out(p: Plan) -> PlanOut:
    return PlanOut.model_validate(p, from_attributes=True)


def sub_out(db: DbDep, s: Subscription) -> SubscriptionOut:
    p = entitlements.plan_of(db, s)
    return SubscriptionOut(
        id=s.id,
        plan_code=p.code,
        plan_name=p.name,
        status=s.status,
        provider=s.provider,
        current_period_start=s.current_period_start,
        current_period_end=s.current_period_end,
        cancel_at_period_end=s.cancel_at_period_end,
        ended_at=s.ended_at,
        lock_version=s.lock_version,
        created_at=s.created_at,
    )


def billing_out(db: DbDep, org_id: uuid.UUID, *, manager: bool, test_mode: bool) -> BillingOut:
    ent = entitlements.entitlement(db, org_id)
    used = entitlements.usage(db, org_id)
    checkout = db.scalars(
        select(Subscription).where(
            Subscription.organization_id == org_id, Subscription.status == "incomplete"
        )
    ).first()
    plans = db.scalars(
        select(Plan).where(Plan.status == "active").order_by(Plan.sort_order, Plan.price_amount)
    ).all()
    payments = None
    if manager:
        payments = [
            PaymentOut.model_validate(x, from_attributes=True)
            for x in db.scalars(
                select(Payment)
                .where(Payment.organization_id == org_id)
                .order_by(Payment.created_at.desc())
                .limit(24)
            )
        ]
    return BillingOut(
        source=ent.source,
        plan=plan_out(ent.plan) if ent.plan else None,
        subscription=sub_out(db, ent.subscription) if ent.subscription else None,
        open_checkout=sub_out(db, checkout) if checkout else None,
        limits={
            k: LimitOut(allowed=getattr(ent.limits, k), used=used[k])
            for k in ("members", "active_projects", "documents_per_month")
        },
        plans=[plan_out(p) for p in plans],
        payments=payments,
        provider=get_provider().name,
        test_mode=test_mode,
        trial_available=not service.had_trial(db, org_id),
    )


def _test_mode(settings: SettingsDep) -> bool:
    return get_provider().name == "test" and settings.app_env != "production"


@router.get("/api/v1/organization/billing")
def get_billing(tenant: TenantDep, db: DbDep, settings: SettingsDep) -> BillingOut:
    return billing_out(
        db,
        tenant.organization_id,
        manager=tenant.role in ("owner", "admin"),
        test_mode=_test_mode(settings),
    )


class SubscribeIn(StrictIn):
    plan_code: str = Field(min_length=2, max_length=40)


class SubscribeOut(BaseModel):
    billing: BillingOut
    checkout_url: str | None


@router.post("/api/v1/organization/billing/subscribe")
def subscribe(
    body: SubscribeIn, tenant: ManagerDep, db: DbDep, settings: SettingsDep
) -> SubscribeOut:
    plan = db.scalars(select(Plan).where(Plan.code == body.plan_code)).first()
    if plan is None:
        raise AppError(404, "plan_not_found", "That plan does not exist")
    started = service.start(
        db,
        get_provider(),
        org_id=tenant.organization_id,
        plan=plan,
        actor=tenant.user_id,
        return_url=f"{settings.public_app_url}/app/billing",
    )
    db.commit()
    return SubscribeOut(
        billing=billing_out(
            db, tenant.organization_id, manager=True, test_mode=_test_mode(settings)
        ),
        checkout_url=started.checkout_url,
    )


class CancelIn(StrictIn):
    lock_version: int


@router.post("/api/v1/organization/billing/cancel")
def cancel(body: CancelIn, tenant: ManagerDep, db: DbDep, settings: SettingsDep) -> BillingOut:
    service.cancel(
        db,
        get_provider(),
        org_id=tenant.organization_id,
        actor=tenant.user_id,
        lock_version=body.lock_version,
    )
    db.commit()
    return billing_out(db, tenant.organization_id, manager=True, test_mode=_test_mode(settings))


class TestPayIn(StrictIn):
    outcome: Literal["paid", "failed"] = "paid"


@router.post("/api/v1/organization/billing/test-checkout/{subscription_id}")
def test_checkout(
    subscription_id: uuid.UUID,
    body: TestPayIn,
    tenant: ManagerDep,
    db: DbDep,
    settings: SettingsDep,
) -> BillingOut:
    """Stands in for the provider's hosted payment page while no real provider is chosen.
    Sends a signed webhook through the normal path. Never available in production."""
    provider = get_provider()
    if not _test_mode(settings) or not isinstance(provider, TestProvider):
        raise AppError(404, "not_found", "Not found")
    sub = db.get(Subscription, subscription_id)
    if sub is None or sub.organization_id != tenant.organization_id or sub.status != "incomplete":
        raise AppError(404, "checkout_not_found", "There is no open checkout to pay")
    plan = entitlements.plan_of(db, sub)
    now = datetime.now(UTC)
    pay_id = f"tpay_{uuid.uuid4().hex[:20]}"
    paid = body.outcome == "paid"
    data = {
        "subscription_ref": str(sub.id),
        "provider_subscription_id": sub.provider_subscription_id,
        "payment_id": pay_id,
        "amount": str(plan.price_amount),
        "currency_code": plan.currency_code,
        "period_start": now.isoformat(),
        "period_end": service.add_interval(now, plan.billing_interval).isoformat(),
        "reason": None if paid else "card_declined",
    }
    ev = {
        "id": f"tevt_{uuid.uuid4().hex[:20]}",
        "type": "checkout.completed" if paid else "invoice.payment_failed",
        "data": data,
    }
    provider.record_payment(
        ProviderPayment(
            pay_id, "captured" if paid else "failed", plan.price_amount, plan.currency_code
        )
    )
    raw = json.dumps(ev).encode()
    service.receive(db, provider, {"X-TSDC-Signature": provider.sign(raw, now)}, raw)
    platform_books.sync_quietly(db)
    return billing_out(db, tenant.organization_id, manager=True, test_mode=True)


@router.post("/api/v1/billing/webhooks/{provider_name}")
async def webhook(provider_name: str, request: Request, db: DbDep) -> dict[str, str]:
    """Called by the payment provider. No session: trust comes only from the signature."""
    provider = get_provider()
    if provider_name != provider.name:
        raise AppError(404, "not_found", "Unknown payment provider")
    body = await request.body()
    if len(body) > MAX_WEBHOOK_BYTES:
        raise AppError(413, "payload_too_large", "Event body is too large")
    try:
        res = service.receive(db, provider, dict(request.headers), body)
    except WebhookRejected as e:
        raise AppError(400, e.code, e.message) from e
    if res.status != "duplicate":
        platform_books.sync_quietly(db)
    return {"status": res.status, "event_id": res.event_id}
