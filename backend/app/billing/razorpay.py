"""Razorpay adapter (open decision 4). Uses the Subscriptions API.

Checkout: a Razorpay plan is created once per plan of ours (our plans are frozen once active, so
the mapping never goes stale; billing stores it in provider_plans), then a Razorpay subscription
is created with our subscription id in notes.subscription_ref. The customer pays on Razorpay's
hosted page (short_url); the result arrives only by webhook.

Webhooks: `X-Razorpay-Signature` is hex HMAC-SHA256 of the raw body with the webhook secret set in
the Razorpay dashboard (PAYMENT_WEBHOOK_SECRET). The delivery id is `X-Razorpay-Event-Id`, which
stays the same on retries, so duplicates are stored once. Razorpay retries for about a day, so
the age limit is RAZORPAY_MAX_EVENT_AGE_HOURS rather than the test provider's few minutes.

Event mapping:
    subscription.charged (paid_count 1)  -> checkout.completed
    subscription.charged (later)         -> invoice.paid
    subscription.pending / .halted       -> invoice.payment_failed
    subscription.cancelled / .completed  -> subscription.cancelled
    anything else                        -> stored and ignored ("razorpay.<event>")

Amounts are in paise (the currency's smallest unit) on the wire and in rupees everywhere else.
Keys are entered by the owner in the environment; nothing here logs them.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx

from app.billing.providers import (
    Checkout,
    CheckoutPlan,
    NormalizedEvent,
    ProviderPayment,
    ProviderUnavailable,
    WebhookRejected,
)
from app.core.config import Settings

log = logging.getLogger(__name__)

PERIODS = {"month": ("monthly", 120), "year": ("yearly", 10)}  # Razorpay period, total_count
PAYMENT_STATUS = {
    "created": "pending",
    "authorized": "pending",
    "captured": "captured",
    "refunded": "refunded",
    "failed": "failed",
}
MAX_PAGES = 50
FUTURE_SKEW = timedelta(minutes=5)


def to_paise(amount: Decimal) -> int:
    v = amount * 100
    if v != v.to_integral_value():
        raise ValueError("amount has more than two decimals")
    return int(v)


def from_paise(v: Any) -> Decimal:
    return (Decimal(int(v)) / 100).quantize(Decimal("0.01"))


def _ts(v: Any) -> datetime | None:
    if v in (None, "", 0):
        return None
    return datetime.fromtimestamp(int(v), UTC)


def _entity(payload: dict[str, Any], name: str) -> dict[str, Any]:
    part = payload.get(name)
    ent = part.get("entity") if isinstance(part, dict) else None
    return ent if isinstance(ent, dict) else {}


@dataclass(frozen=True)
class Delivery:
    event_id: str
    event: str
    payload: dict[str, Any]
    signed_at: datetime
    body: dict[str, Any]


def verify_delivery(
    settings: Settings, headers: dict[str, str], body: bytes, now: datetime
) -> Delivery:
    """Check a Razorpay webhook's signature and age; used by billing and the marketplace."""
    h = {k.lower(): v for k, v in headers.items()}
    sig = h.get("x-razorpay-signature")
    if not sig:
        raise WebhookRejected("signature_missing", "Signature header missing")
    secret = settings.payment_webhook_secret
    if secret is None:
        raise WebhookRejected("signature_invalid", "Webhook secret is not configured")
    expected = hmac.new(secret.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig.strip()):
        raise WebhookRejected("signature_invalid", "Signature does not match")
    event_id = (h.get("x-razorpay-event-id") or "").strip()
    try:
        ev = json.loads(body)
        event = str(ev["event"])
        payload = ev.get("payload") or {}
        signed_at = _ts(ev["created_at"])
    except (ValueError, KeyError, TypeError) as e:
        raise WebhookRejected("payload_invalid", "Event body is not valid") from e
    if not event_id or not isinstance(payload, dict) or signed_at is None:
        raise WebhookRejected("payload_invalid", "Event body is not valid")
    max_age = timedelta(hours=settings.razorpay_max_event_age_hours)
    if signed_at < now - max_age or signed_at > now + FUTURE_SKEW:
        raise WebhookRejected("signature_expired", "Event is too old or from the future")
    return Delivery(event_id, event, payload, signed_at, ev)


def entity(payload: dict[str, Any], name: str) -> dict[str, Any]:
    return _entity(payload, name)


@dataclass
class RazorpayProvider:
    settings: Settings
    transport: httpx.BaseTransport | None = None  # tests inject a mock transport
    name: str = "razorpay"
    _client: httpx.Client | None = field(default=None, repr=False)

    # ---------------------------------------------------------------- HTTP

    def _http(self) -> httpx.Client:
        if self._client is None:
            s = self.settings
            if not s.razorpay_key_id or s.razorpay_key_secret is None:
                raise ProviderUnavailable("Razorpay keys are not configured")
            self._client = httpx.Client(
                base_url=s.razorpay_api_base,
                auth=(s.razorpay_key_id, s.razorpay_key_secret.get_secret_value()),
                timeout=15.0,
                transport=self.transport,
            )
        return self._client

    def call(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        """One API call; raises ProviderUnavailable. Also used by the marketplace adapter."""
        return self._call(method, path, **kw)

    def _call(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        try:
            r = self._http().request(method, path, **kw)
        except httpx.HTTPError as e:
            raise ProviderUnavailable(f"Razorpay could not be reached ({type(e).__name__})") from e
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400:
            err = data.get("error") if isinstance(data, dict) else None
            desc = err.get("description") if isinstance(err, dict) else None
            raise ProviderUnavailable(
                f"Razorpay refused {method} {path.split('?')[0]}: {r.status_code}"
                + (f" {desc}" if desc else ""),
                r.status_code,
            )
        if not isinstance(data, dict):
            raise ProviderUnavailable("Razorpay sent an unexpected answer")
        return data

    # ---------------------------------------------------------------- checkout

    def create_checkout(
        self, *, subscription_id: uuid.UUID, plan: CheckoutPlan, return_url: str
    ) -> Checkout:
        if plan.interval not in PERIODS:
            raise ProviderUnavailable(f"Razorpay has no period for interval {plan.interval}")
        period, total_count = PERIODS[plan.interval]
        new_plan_id: str | None = None
        rp_plan = plan.provider_plan_id
        if rp_plan is None:
            made = self._call(
                "POST",
                "/plans",
                json={
                    "period": period,
                    "interval": 1,
                    "item": {
                        "name": plan.name[:250],
                        "amount": to_paise(plan.amount),
                        "currency": plan.currency_code,
                        "description": f"Tanish Solar Design Cloud plan {plan.code}",
                    },
                    "notes": {"plan_id": str(plan.id), "plan_code": plan.code},
                },
            )
            rp_plan = new_plan_id = str(made["id"])
        sub = self._call(
            "POST",
            "/subscriptions",
            json={
                "plan_id": rp_plan,
                "total_count": total_count,
                "quantity": 1,
                "customer_notify": 1,
                "notes": {"subscription_ref": str(subscription_id), "plan_code": plan.code},
            },
        )
        url = sub.get("short_url")
        if not url or not sub.get("id"):
            raise ProviderUnavailable("Razorpay did not return a payment link")
        return Checkout(
            url=str(url), provider_subscription_id=str(sub["id"]), provider_plan_id=new_plan_id
        )

    def cancel(self, provider_subscription_id: str, *, at_period_end: bool) -> None:
        try:
            self._call(
                "POST",
                f"/subscriptions/{provider_subscription_id}/cancel",
                json={"cancel_at_cycle_end": 1 if at_period_end else 0},
            )
        except ProviderUnavailable as e:
            # 400 means Razorpay will not cancel it because it already ended (cancelled,
            # completed or expired); nothing is left to charge, so that is not an error.
            if e.status == 400:
                log.info("razorpay subscription was already ended")
                return
            raise

    # ---------------------------------------------------------------- webhooks

    def verify_webhook(
        self, headers: dict[str, str], body: bytes, now: datetime
    ) -> NormalizedEvent:
        d = verify_delivery(self.settings, headers, body, now)
        event_id, event, payload, signed_at, ev = (
            d.event_id,
            d.event,
            d.payload,
            d.signed_at,
            d.body,
        )
        sub = _entity(payload, "subscription")
        pay = _entity(payload, "payment")
        notes = sub.get("notes") if isinstance(sub.get("notes"), dict) else {}
        etype = f"razorpay.{event}"
        reason: str | None = None
        if event == "subscription.charged":
            etype = "checkout.completed" if int(sub.get("paid_count") or 0) <= 1 else "invoice.paid"
        elif event in ("subscription.pending", "subscription.halted"):
            etype = "invoice.payment_failed"
            reason = pay.get("error_description") or event.split(".", 1)[1]
        elif event in ("subscription.cancelled", "subscription.completed"):
            etype = "subscription.cancelled"
            reason = event.split(".", 1)[1]
        try:
            amount = from_paise(pay["amount"]) if pay.get("amount") is not None else None
        except (ValueError, TypeError) as e:
            raise WebhookRejected("payload_invalid", "Payment amount is not valid") from e
        currency = pay.get("currency")
        return NormalizedEvent(
            event_id=event_id,
            type=etype,
            signed_at=signed_at,
            payload=ev,
            subscription_ref=(notes or {}).get("subscription_ref"),
            provider_subscription_id=sub.get("id"),
            payment_id=pay.get("id"),
            amount=amount,
            currency_code=str(currency).upper() if currency else None,
            period_start=_ts(sub.get("current_start")),
            period_end=_ts(sub.get("current_end")),
            reason=reason,
        )

    # ---------------------------------------------------------------- reconciliation

    def list_payments(self, since: datetime) -> list[ProviderPayment]:
        """Subscription payments since a time. Only payments with an invoice are included:
        Razorpay raises an invoice for every subscription charge, so one-off payments taken on
        the same account for other business do not show up as differences."""
        out: list[ProviderPayment] = []
        skip = 0
        for _ in range(MAX_PAGES):
            page = self._call(
                "GET",
                "/payments",
                params={"from": int(since.timestamp()), "count": 100, "skip": skip},
            )
            items = page.get("items") or []
            for p in items:
                if not p.get("invoice_id"):
                    continue
                out.append(
                    ProviderPayment(
                        payment_id=str(p["id"]),
                        status=PAYMENT_STATUS.get(str(p.get("status")), "pending"),
                        amount=from_paise(p.get("amount") or 0),
                        currency_code=str(p.get("currency") or "").upper(),
                    )
                )
            if len(items) < 100:
                break
            skip += 100
        return out
