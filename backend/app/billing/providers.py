"""Payment provider adapters. Billing logic only talks to the PaymentProvider protocol.

Two adapters: the built-in test provider (local work and automated tests) and Razorpay
(open decision 4, chosen by the owner). Each implements the same methods and maps its own
event names onto NormalizedEvent; the rest of billing never sees provider details.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from app.core.config import Settings, get_settings

EVENT_TYPES = (
    "checkout.completed",  # first payment taken; subscription starts
    "invoice.paid",  # renewal paid; period moves on
    "invoice.payment_failed",  # renewal failed; subscription goes past_due
    "subscription.cancelled",  # provider ended it
)


class WebhookRejected(Exception):  # noqa: N818 - reads better at call sites
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CheckoutPlan:
    id: uuid.UUID
    code: str
    name: str
    amount: Decimal
    currency_code: str
    interval: str  # month | year
    provider_plan_id: str | None = None  # remembered from an earlier checkout, if any


@dataclass(frozen=True)
class Checkout:
    url: str
    provider_subscription_id: str
    provider_plan_id: str | None = None  # new provider-side plan to remember


class ProviderUnavailable(Exception):  # noqa: N818
    """The provider's API could not be reached or refused the call."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class NormalizedEvent:
    event_id: str
    type: str
    signed_at: datetime
    payload: dict[str, Any]
    subscription_ref: str | None = None  # our subscription id, sent at checkout
    provider_subscription_id: str | None = None
    payment_id: str | None = None
    amount: Decimal | None = None
    currency_code: str | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    reason: str | None = None


@dataclass(frozen=True)
class ProviderPayment:
    payment_id: str
    status: str
    amount: Decimal
    currency_code: str


class PaymentProvider(Protocol):
    name: str

    def create_checkout(
        self, *, subscription_id: uuid.UUID, plan: CheckoutPlan, return_url: str
    ) -> Checkout: ...

    def cancel(self, provider_subscription_id: str, *, at_period_end: bool) -> None: ...

    def verify_webhook(
        self, headers: dict[str, str], body: bytes, now: datetime
    ) -> NormalizedEvent: ...

    def list_payments(self, since: datetime) -> list[ProviderPayment]: ...


def _secret(settings: Settings) -> bytes:
    if settings.payment_webhook_secret is not None:
        return settings.payment_webhook_secret.get_secret_value().encode()
    # Local and test: derive a stable secret so no extra setting is needed.
    key = settings.app_secret_key.get_secret_value().encode()
    return hmac.new(key, b"tsdc-test-payment-webhook", hashlib.sha256).digest()


def _dt(v: Any) -> datetime | None:
    if v is None:
        return None
    return datetime.fromisoformat(str(v)).astimezone(UTC)


@dataclass
class TestProvider:
    """Behaves like a hosted provider: signs webhooks with HMAC-SHA256 over "<t>.<body>"
    in the header `X-TSDC-Signature: t=<unix seconds>,v1=<hex>`. Its own ledger of payments is
    kept in memory (reconciliation compares against it)."""

    __test__ = False  # not a pytest test class

    settings: Settings
    name: str = "test"
    ledger: dict[str, ProviderPayment] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    cancelled: dict[str, bool] = field(default_factory=dict)  # ref -> at_period_end

    def create_checkout(
        self, *, subscription_id: uuid.UUID, plan: CheckoutPlan, return_url: str
    ) -> Checkout:
        ref = f"tsub_{uuid.uuid4().hex[:20]}"
        return Checkout(
            url=f"{return_url}?test_checkout={subscription_id}", provider_subscription_id=ref
        )

    def cancel(self, provider_subscription_id: str, *, at_period_end: bool) -> None:
        with self._lock:
            self.cancelled[provider_subscription_id] = at_period_end

    def sign(self, body: bytes, at: datetime) -> str:
        t = str(int(at.timestamp()))
        mac = hmac.new(_secret(self.settings), t.encode() + b"." + body, hashlib.sha256).hexdigest()
        return f"t={t},v1={mac}"

    def record_payment(self, p: ProviderPayment) -> None:
        with self._lock:
            self.ledger[p.payment_id] = p

    def verify_webhook(
        self, headers: dict[str, str], body: bytes, now: datetime
    ) -> NormalizedEvent:
        raw = {k.lower(): v for k, v in headers.items()}.get("x-tsdc-signature")
        if not raw:
            raise WebhookRejected("signature_missing", "Signature header missing")
        parts = dict(p.split("=", 1) for p in raw.split(",") if "=" in p)
        t, sig = parts.get("t", ""), parts.get("v1", "")
        if not t.isdigit() or not sig:
            raise WebhookRejected("signature_invalid", "Signature header malformed")
        expected = hmac.new(
            _secret(self.settings), t.encode() + b"." + body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, sig):
            raise WebhookRejected("signature_invalid", "Signature does not match")
        signed_at = datetime.fromtimestamp(int(t), UTC)
        if abs((now - signed_at).total_seconds()) > self.settings.payment_webhook_tolerance_seconds:
            raise WebhookRejected("signature_expired", "Signature is too old or from the future")
        try:
            ev = json.loads(body)
            data = ev["data"]
            event_id, etype = str(ev["id"]), str(ev["type"])
        except (ValueError, KeyError, TypeError) as e:
            raise WebhookRejected("payload_invalid", "Event body is not valid") from e
        if not isinstance(data, dict) or not event_id:
            raise WebhookRejected("payload_invalid", "Event body is not valid")
        amount = data.get("amount")
        return NormalizedEvent(
            event_id=event_id,
            type=etype,
            signed_at=signed_at,
            payload=ev,
            subscription_ref=data.get("subscription_ref"),
            provider_subscription_id=data.get("provider_subscription_id"),
            payment_id=data.get("payment_id"),
            amount=Decimal(str(amount)) if amount is not None else None,
            currency_code=data.get("currency_code"),
            period_start=_dt(data.get("period_start")),
            period_end=_dt(data.get("period_end")),
            reason=data.get("reason"),
        )

    def list_payments(self, since: datetime) -> list[ProviderPayment]:
        with self._lock:
            return list(self.ledger.values())


_provider: PaymentProvider | None = None


def get_provider() -> PaymentProvider:
    global _provider
    if _provider is None:
        s = get_settings()
        if s.payment_provider == "test":
            _provider = TestProvider(s)
        elif s.payment_provider == "razorpay":
            from app.billing.razorpay import RazorpayProvider  # needs the types above

            _provider = RazorpayProvider(s)
    if _provider is None:  # pragma: no cover - Settings only allows known providers
        raise RuntimeError("no payment provider configured")
    return _provider


def set_provider(p: PaymentProvider | None) -> None:
    """Tests swap the provider."""
    global _provider
    _provider = p
