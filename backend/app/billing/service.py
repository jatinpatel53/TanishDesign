"""Subscriptions and payment webhooks. Provider-neutral: see providers.py."""

from __future__ import annotations

import calendar
import hashlib
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.audit import record
from app.billing import entitlements
from app.billing.entitlements import CURRENT, current_subscription
from app.billing.providers import (
    CheckoutPlan,
    NormalizedEvent,
    PaymentProvider,
    ProviderUnavailable,
    WebhookRejected,
    get_provider,
)
from app.db.models import Payment, PaymentEvent, Plan, ProviderPlan, Subscription

log = logging.getLogger(__name__)

PAST_DUE_GRACE = timedelta(days=7)
CHECKOUT_TTL = timedelta(days=1)


def add_interval(start: datetime, interval: str, count: int = 1) -> datetime:
    if interval == "year":
        months = 12 * count
    elif interval == "month":
        months = count
    else:  # pragma: no cover - guarded by the database
        raise ValueError(interval)
    y, m = divmod(start.month - 1 + months, 12)
    year, month = start.year + y, m + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def _end(db: Session, sub: Subscription, status: str, actor: uuid.UUID | None, why: str) -> None:
    sub.status = status
    sub.ended_at = datetime.now(UTC)
    sub.lock_version += 1
    record(
        db,
        action="billing.subscription_ended",
        resource_type="subscription",
        resource_id=sub.id,
        organization_id=sub.organization_id,
        actor_user_id=actor,
        metadata={"status": status, "reason": why},
    )


def unavailable(e: ProviderUnavailable) -> AppError:
    log.warning("payment provider call failed", extra={"detail": e.message})
    return AppError(
        502,
        "payment_provider_unavailable",
        "The payment provider could not be reached. Nothing was charged; try again shortly.",
    )


def stop_at_provider(provider: PaymentProvider, sub: Subscription, *, at_period_end: bool) -> None:
    """Tell the provider to stop charging for a subscription we are ending or replacing.
    Raises ProviderUnavailable; callers decide whether that blocks the change."""
    if sub.provider == provider.name and sub.provider_subscription_id:
        provider.cancel(sub.provider_subscription_id, at_period_end=at_period_end)


def had_trial(db: Session, org_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(Subscription.id)
            .where(Subscription.organization_id == org_id, Subscription.status != "incomplete")
            .limit(1)
        )
        is not None
    )


@dataclass
class Started:
    subscription: Subscription
    checkout_url: str | None


def start(
    db: Session,
    provider: PaymentProvider,
    *,
    org_id: uuid.UUID,
    plan: Plan,
    actor: uuid.UUID,
    return_url: str,
) -> Started:
    """Choose a plan. Free plans and first trials start at once; paid plans open a checkout and
    start when the provider confirms payment (webhook)."""
    if plan.status != "active":
        raise AppError(422, "plan_not_available", "That plan is not available")
    current = current_subscription(db, org_id, lock=True)
    if current is not None and current.plan_id == plan.id and current.status != "past_due":
        raise AppError(409, "already_on_plan", "You are already on this plan")
    if (
        plan.price_amount == 0
        and current is not None
        and current.status == "active"
        and entitlements.plan_of(db, current).price_amount > 0
    ):
        raise AppError(
            409,
            "downgrade_at_period_end",
            "Your current plan is paid until the end of its period. Cancel it instead, and the "
            "company moves to the free plan when the period ends.",
        )
    now = datetime.now(UTC)
    # Only one open checkout: a new choice replaces an unfinished one.
    for old in db.scalars(
        select(Subscription)
        .where(Subscription.organization_id == org_id, Subscription.status == "incomplete")
        .with_for_update()
    ):
        try:  # its payment link must stop working, or the old plan could still be paid
            stop_at_provider(provider, old, at_period_end=False)
        except ProviderUnavailable as e:
            raise unavailable(e) from e
        _end(db, old, "expired", actor, "replaced_by_new_checkout")
    db.flush()

    immediate = plan.price_amount == 0 or (plan.trial_days > 0 and not had_trial(db, org_id))
    if immediate:
        if current is not None:
            try:
                stop_at_provider(provider, current, at_period_end=False)
            except ProviderUnavailable as e:
                raise unavailable(e) from e
            _end(db, current, "cancelled", actor, "plan_changed")
            db.flush()
        trial = plan.price_amount > 0
        end = (
            now + timedelta(days=plan.trial_days)
            if trial
            else add_interval(now, plan.billing_interval)
        )
        sub = Subscription(
            organization_id=org_id,
            plan_id=plan.id,
            status="trialing" if trial else "active",
            current_period_start=now,
            current_period_end=end,
            created_by=actor,
        )
        db.add(sub)
        db.flush()
        record(
            db,
            action="billing.subscription_started",
            resource_type="subscription",
            resource_id=sub.id,
            organization_id=org_id,
            actor_user_id=actor,
            metadata={"plan": plan.code, "status": sub.status},
        )
        return Started(sub, None)

    sub = Subscription(
        organization_id=org_id,
        plan_id=plan.id,
        status="incomplete",
        current_period_start=now,
        current_period_end=add_interval(now, plan.billing_interval),
        created_by=actor,
    )
    db.add(sub)
    db.flush()
    known = db.scalars(
        select(ProviderPlan.provider_plan_id).where(
            ProviderPlan.provider == provider.name, ProviderPlan.plan_id == plan.id
        )
    ).first()
    try:
        co = provider.create_checkout(
            subscription_id=sub.id,
            plan=CheckoutPlan(
                id=plan.id,
                code=plan.code,
                name=plan.name,
                amount=plan.price_amount,
                currency_code=plan.currency_code,
                interval=plan.billing_interval,
                provider_plan_id=known,
            ),
            return_url=return_url,
        )
    except ProviderUnavailable as e:
        raise unavailable(e) from e
    if co.provider_plan_id and co.provider_plan_id != known:
        db.execute(
            insert(ProviderPlan)
            .values(provider=provider.name, plan_id=plan.id, provider_plan_id=co.provider_plan_id)
            .on_conflict_do_nothing(index_elements=["provider", "plan_id"])
        )
    sub.provider = provider.name
    sub.provider_subscription_id = co.provider_subscription_id
    record(
        db,
        action="billing.checkout_started",
        resource_type="subscription",
        resource_id=sub.id,
        organization_id=org_id,
        actor_user_id=actor,
        metadata={"plan": plan.code},
    )
    return Started(sub, co.url)


def cancel(
    db: Session,
    provider: PaymentProvider,
    *,
    org_id: uuid.UUID,
    actor: uuid.UUID,
    lock_version: int,
) -> Subscription:
    sub = current_subscription(db, org_id, lock=True)
    if sub is None:
        raise AppError(404, "no_subscription", "There is no subscription to cancel")
    if sub.lock_version != lock_version:
        raise AppError(409, "subscription_conflict", "The subscription changed; reload and retry")
    try:  # no further charges; access continues to the end of the paid period
        stop_at_provider(provider, sub, at_period_end=True)
    except ProviderUnavailable as e:
        raise unavailable(e) from e
    sub.cancel_at_period_end = True
    sub.lock_version += 1
    record(
        db,
        action="billing.subscription_cancel_requested",
        resource_type="subscription",
        resource_id=sub.id,
        organization_id=org_id,
        actor_user_id=actor,
        metadata={"period_end": sub.current_period_end.isoformat()},
    )
    return sub


# ---------------------------------------------------------------- webhooks


@dataclass
class WebhookResult:
    status: str  # processed, ignored, duplicate
    event_id: str
    detail: str | None = None


def receive(
    db: Session, provider: PaymentProvider, headers: dict[str, str], body: bytes
) -> WebhookResult:
    """Verify, store once, then process. Safe to call again for the same delivery."""
    now = datetime.now(UTC)
    ev = provider.verify_webhook(headers, body, now)  # raises WebhookRejected
    digest = hashlib.sha256(body).hexdigest()
    db.execute(
        insert(PaymentEvent)
        .values(
            provider=provider.name,
            provider_event_id=ev.event_id,
            event_type=ev.type,
            payload=ev.payload,
            payload_sha256=digest,
            signed_at=ev.signed_at,
        )
        .on_conflict_do_nothing(index_elements=["provider", "provider_event_id"])
    )
    db.commit()
    row = db.scalars(
        select(PaymentEvent)
        .where(
            PaymentEvent.provider == provider.name, PaymentEvent.provider_event_id == ev.event_id
        )
        .with_for_update()
    ).one()
    if row.payload_sha256 != digest:
        db.rollback()
        raise WebhookRejected(
            "event_id_reused", "This event id was already used for a different body"
        )
    if row.outcome in ("processed", "ignored"):
        db.rollback()
        return WebhookResult("duplicate", ev.event_id)
    try:
        outcome, detail, org = _apply(db, provider, ev)
    except AppError as e:
        db.rollback()
        _mark(db, provider, ev, "failed", e.message, None)
        raise
    except Exception as e:
        db.rollback()
        log.exception("payment event failed", extra={"event_id": ev.event_id})
        _mark(db, provider, ev, "failed", type(e).__name__, None)
        raise
    row.outcome = outcome
    row.error = detail
    row.organization_id = org
    row.processed_at = datetime.now(UTC)
    db.commit()
    return WebhookResult(outcome, ev.event_id, detail)


def _mark(
    db: Session,
    provider: PaymentProvider,
    ev: NormalizedEvent,
    outcome: str,
    err: str,
    org: uuid.UUID | None,
) -> None:
    row = db.scalars(
        select(PaymentEvent).where(
            PaymentEvent.provider == provider.name, PaymentEvent.provider_event_id == ev.event_id
        )
    ).one()
    row.outcome, row.error, row.processed_at = outcome, err[:500], datetime.now(UTC)
    if org is not None:
        row.organization_id = org
    db.commit()


def _payment(
    db: Session, provider: PaymentProvider, ev: NormalizedEvent, sub: Subscription, status: str
) -> None:
    if not ev.payment_id or ev.amount is None or not ev.currency_code:
        raise AppError(
            422, "payment_details_missing", "Event has no payment id, amount or currency"
        )
    existing = db.scalars(
        select(Payment)
        .where(Payment.provider == provider.name, Payment.provider_payment_id == ev.payment_id)
        .with_for_update()
    ).first()
    now = datetime.now(UTC)
    if existing is None:
        db.add(
            Payment(
                organization_id=sub.organization_id,
                subscription_id=sub.id,
                provider=provider.name,
                provider_payment_id=ev.payment_id,
                status=status,
                amount=ev.amount,
                currency_code=ev.currency_code,
                period_start=ev.period_start,
                period_end=ev.period_end,
                failure_reason=ev.reason if status == "failed" else None,
                paid_at=now if status == "captured" else None,
            )
        )
    elif existing.status == "pending":
        existing.status = status
        existing.paid_at = now if status == "captured" else None
        existing.failure_reason = ev.reason if status == "failed" else None
    db.flush()


def _by_provider_ref(
    db: Session, provider: PaymentProvider, ref: str | None
) -> Subscription | None:
    if not ref:
        return None
    return db.scalars(
        select(Subscription)
        .where(Subscription.provider == provider.name, Subscription.provider_subscription_id == ref)
        .with_for_update()
    ).first()


def _apply(
    db: Session, provider: PaymentProvider, ev: NormalizedEvent
) -> tuple[str, str | None, uuid.UUID | None]:
    if ev.type == "checkout.completed":
        sub = None
        if ev.subscription_ref:
            try:
                sid = uuid.UUID(ev.subscription_ref)
            except ValueError:
                return "ignored", "unknown_subscription", None
            sub = db.scalars(
                select(Subscription).where(Subscription.id == sid).with_for_update()
            ).first()
        if sub is None or sub.provider_subscription_id != ev.provider_subscription_id:
            return "ignored", "unknown_subscription", None
        if sub.status != "incomplete":
            return "ignored", f"subscription_{sub.status}", sub.organization_id
        plan = entitlements.plan_of(db, sub)
        if ev.amount != plan.price_amount or ev.currency_code != plan.currency_code:
            _payment(db, provider, ev, sub, "captured")
            return "ignored", "amount_mismatch_needs_review", sub.organization_id
        _payment(db, provider, ev, sub, "captured")
        current = current_subscription(db, sub.organization_id, lock=True)
        if current is not None:
            # Raises ProviderUnavailable: the event fails and the provider retries it later,
            # rather than leaving the old plan charging alongside the new one.
            stop_at_provider(provider, current, at_period_end=False)
            _end(db, current, "cancelled", None, "plan_changed")
            db.flush()
        start_at = ev.period_start or datetime.now(UTC)
        sub.status = "active"
        sub.current_period_start = start_at
        sub.current_period_end = ev.period_end or add_interval(start_at, plan.billing_interval)
        sub.lock_version += 1
        record(
            db,
            action="billing.subscription_started",
            resource_type="subscription",
            resource_id=sub.id,
            organization_id=sub.organization_id,
            actor_user_id=None,
            metadata={"plan": plan.code, "status": "active", "via": provider.name},
        )
        return "processed", None, sub.organization_id

    sub = _by_provider_ref(db, provider, ev.provider_subscription_id)
    if sub is None:
        return "ignored", "unknown_subscription", None
    org = sub.organization_id
    if sub.status not in CURRENT:
        if ev.type in ("invoice.paid", "invoice.payment_failed") and ev.payment_id:
            _payment(db, provider, ev, sub, "captured" if ev.type == "invoice.paid" else "failed")
        return "ignored", f"subscription_{sub.status}", org
    if ev.type == "invoice.paid":
        _payment(db, provider, ev, sub, "captured")
        if ev.period_end and ev.period_end > sub.current_period_end:
            sub.current_period_start = ev.period_start or sub.current_period_end
            sub.current_period_end = ev.period_end
        sub.status = "active"
        sub.lock_version += 1
        return "processed", None, org
    if ev.type == "invoice.payment_failed":
        if ev.payment_id:  # Razorpay may report a failed renewal without the payment itself
            _payment(db, provider, ev, sub, "failed")
        sub.status = "past_due"
        sub.lock_version += 1
        return "processed", None, org
    if ev.type == "subscription.cancelled":
        _end(db, sub, "cancelled", None, "cancelled_at_provider")
        return "processed", None, org
    return "ignored", "unhandled_event_type", org


# ---------------------------------------------------------------- housekeeping


def sweep(
    db: Session, now: datetime | None = None, provider: PaymentProvider | None = None
) -> dict[str, int]:
    """End subscriptions whose time is up. Run daily (task billing.sweep)."""
    n = now or datetime.now(UTC)
    counts = {"cancelled": 0, "expired": 0, "checkouts_expired": 0}
    for sub in db.scalars(
        select(Subscription)
        .where(Subscription.status.in_(CURRENT + ("incomplete",)))
        .with_for_update()
    ):
        if sub.status == "incomplete":
            if sub.created_at < n - CHECKOUT_TTL:
                if sub.provider_subscription_id:
                    try:  # best effort: the link stops working; a late payment still shows
                        stop_at_provider(provider or get_provider(), sub, at_period_end=False)
                    except ProviderUnavailable as e:
                        log.warning("could not expire checkout at provider", extra={"d": e.message})
                _end(db, sub, "expired", None, "checkout_not_completed")
                counts["checkouts_expired"] += 1
        elif sub.cancel_at_period_end and sub.current_period_end <= n:
            _end(db, sub, "cancelled", None, "cancelled_at_period_end")
            counts["cancelled"] += 1
        elif sub.status == "trialing" and sub.current_period_end <= n:
            _end(db, sub, "expired", None, "trial_ended")
            counts["expired"] += 1
        elif sub.current_period_end + PAST_DUE_GRACE <= n:
            _end(db, sub, "expired", None, "not_renewed")
            counts["expired"] += 1
    db.commit()
    return counts


@dataclass
class Reconciliation:
    checked: int = 0
    missing_locally: list[str] = field(default_factory=list)
    missing_at_provider: list[str] = field(default_factory=list)
    mismatched: list[dict[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.missing_locally or self.missing_at_provider or self.mismatched)


def reconcile(db: Session, provider: PaymentProvider, since: datetime) -> Reconciliation:
    """Compare our payments with the provider's list; report differences, change nothing."""
    theirs = {p.payment_id: p for p in provider.list_payments(since)}
    ours = {
        p.provider_payment_id: p
        for p in db.scalars(
            select(Payment).where(Payment.provider == provider.name, Payment.created_at >= since)
        )
    }
    rep = Reconciliation(checked=len(set(theirs) | set(ours)))
    for pid, tp in sorted(theirs.items()):
        op = ours.get(pid)
        if op is None:
            rep.missing_locally.append(pid)
        elif (
            op.status != tp.status or op.amount != tp.amount or op.currency_code != tp.currency_code
        ):
            rep.mismatched.append(
                {
                    "payment_id": pid,
                    "ours": f"{op.status} {op.currency_code} {op.amount}",
                    "theirs": f"{tp.status} {tp.currency_code} {tp.amount}",
                }
            )
    rep.missing_at_provider = sorted(pid for pid in ours if pid not in theirs)
    return rep


def money(v: Decimal) -> str:
    return f"{v:.2f}"
