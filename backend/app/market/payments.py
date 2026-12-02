"""Marketplace payment adapters (ADR-0004). Marketplace logic only talks to MarketPayments.

The company pays the platform through a hosted payment link. The platform holds the money until
delivery is confirmed, then transfers the supplier's payout to the supplier's linked account
(Razorpay Route), or refunds the company. Two adapters, as for billing: the built-in test one
(local work and tests) and Razorpay. PAYMENT_PROVIDER chooses both billing's and this one.
"""

from __future__ import annotations

import hmac
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from app.billing.providers import ProviderUnavailable, WebhookRejected, _secret
from app.core.config import Settings, get_settings

EVENT_TYPES = (
    "payment.paid",  # the link was paid in full
    "payment.expired",  # the link expired or was cancelled unpaid
)

__all__ = [
    "EVENT_TYPES",
    "MarketEvent",
    "MarketPayments",
    "PaymentLink",
    "ProviderUnavailable",
    "TestMarketPayments",
    "WebhookRejected",
    "get_market_payments",
    "set_market_payments",
]


@dataclass(frozen=True)
class PaymentLink:
    link_id: str
    url: str


@dataclass(frozen=True)
class MarketEvent:
    event_id: str
    type: str  # one of EVENT_TYPES, or "<provider>.<event>" to store and ignore
    signed_at: datetime
    payload: dict[str, Any]
    order_ref: str | None = None  # our order id, sent when the link was made
    link_id: str | None = None
    payment_id: str | None = None
    amount: Decimal | None = None
    currency_code: str | None = None


class MarketPayments(Protocol):
    name: str

    def create_link(
        self,
        *,
        order_id: uuid.UUID,
        number: int,
        amount: Decimal,
        customer_name: str,
        customer_email: str,
        expires_at: datetime,
        return_url: str,
    ) -> PaymentLink: ...

    def cancel_link(self, link_id: str) -> None: ...

    def transfer(
        self, *, payment_id: str, account_id: str, amount: Decimal, order_id: uuid.UUID
    ) -> str: ...

    def refund(self, *, payment_id: str, amount: Decimal, order_id: uuid.UUID) -> str: ...

    def verify_webhook(
        self, headers: dict[str, str], body: bytes, now: datetime
    ) -> MarketEvent: ...


@dataclass
class TestMarketPayments:
    """In-memory stand-in. Webhooks are signed like billing's test provider:
    `X-TSDC-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<body>">`."""

    __test__ = False

    settings: Settings
    name: str = "test"
    links: dict[str, dict[str, Any]] = field(default_factory=dict)
    transfers: list[dict[str, Any]] = field(default_factory=list)
    refunds: list[dict[str, Any]] = field(default_factory=list)
    fail_next: str | None = None  # "transfer" | "refund" | "link": next such call fails
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _maybe_fail(self, what: str) -> None:
        if self.fail_next == what:
            self.fail_next = None
            raise ProviderUnavailable(f"test provider refused the {what}")

    def create_link(
        self,
        *,
        order_id: uuid.UUID,
        number: int,
        amount: Decimal,
        customer_name: str,
        customer_email: str,
        expires_at: datetime,
        return_url: str,
    ) -> PaymentLink:
        self._maybe_fail("link")
        link_id = f"tlink_{uuid.uuid4().hex[:20]}"
        with self._lock:
            self.links[link_id] = {"order_ref": str(order_id), "amount": amount, "status": "open"}
        return PaymentLink(link_id, f"{return_url}?test_pay=1")

    def cancel_link(self, link_id: str) -> None:
        with self._lock:
            if link_id in self.links:
                self.links[link_id]["status"] = "cancelled"

    def transfer(
        self, *, payment_id: str, account_id: str, amount: Decimal, order_id: uuid.UUID
    ) -> str:
        self._maybe_fail("transfer")
        tid = f"ttrf_{uuid.uuid4().hex[:20]}"
        with self._lock:
            self.transfers.append(
                {"id": tid, "payment_id": payment_id, "account": account_id, "amount": amount}
            )
        return tid

    def refund(self, *, payment_id: str, amount: Decimal, order_id: uuid.UUID) -> str:
        self._maybe_fail("refund")
        rid = f"trfnd_{uuid.uuid4().hex[:20]}"
        with self._lock:
            self.refunds.append({"id": rid, "payment_id": payment_id, "amount": amount})
        return rid

    def sign(self, body: bytes, at: datetime) -> str:
        t = str(int(at.timestamp()))
        mac = hmac.new(_secret(self.settings), t.encode() + b"." + body, "sha256").hexdigest()
        return f"t={t},v1={mac}"

    def paid_event(self, link_id: str, *, amount: Decimal | None = None) -> bytes:
        """A signed-ready 'paid' event for a link, as the provider would send it."""
        link = self.links[link_id]
        return json.dumps(
            {
                "id": f"tevt_{uuid.uuid4().hex[:20]}",
                "type": "payment.paid",
                "data": {
                    "order_ref": link["order_ref"],
                    "link_id": link_id,
                    "payment_id": f"tpay_{uuid.uuid4().hex[:20]}",
                    "amount": str(amount if amount is not None else link["amount"]),
                    "currency_code": "INR",
                },
            }
        ).encode()

    def verify_webhook(self, headers: dict[str, str], body: bytes, now: datetime) -> MarketEvent:
        raw = {k.lower(): v for k, v in headers.items()}.get("x-tsdc-signature")
        if not raw:
            raise WebhookRejected("signature_missing", "Signature header missing")
        parts = dict(p.split("=", 1) for p in raw.split(",") if "=" in p)
        t, sig = parts.get("t", ""), parts.get("v1", "")
        if not t.isdigit() or not sig:
            raise WebhookRejected("signature_invalid", "Signature header malformed")
        expected = hmac.new(_secret(self.settings), t.encode() + b"." + body, "sha256").hexdigest()
        if not hmac.compare_digest(expected, sig):
            raise WebhookRejected("signature_invalid", "Signature does not match")
        signed_at = datetime.fromtimestamp(int(t), UTC)
        if abs((now - signed_at).total_seconds()) > self.settings.payment_webhook_tolerance_seconds:
            raise WebhookRejected("signature_expired", "Signature is too old or from the future")
        try:
            ev = json.loads(body)
            data = ev["data"]
            event_id, etype = str(ev["id"]), str(ev["type"])
            amount = data.get("amount")
            return MarketEvent(
                event_id=event_id,
                type=etype,
                signed_at=signed_at,
                payload=ev,
                order_ref=data.get("order_ref"),
                link_id=data.get("link_id"),
                payment_id=data.get("payment_id"),
                amount=Decimal(str(amount)) if amount is not None else None,
                currency_code=data.get("currency_code"),
            )
        except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as e:
            raise WebhookRejected("payload_invalid", "Event body is not valid") from e


_payments: MarketPayments | None = None


def get_market_payments() -> MarketPayments:
    global _payments
    if _payments is None:
        s = get_settings()
        if s.payment_provider == "razorpay":
            from app.market.razorpay import RazorpayMarketPayments

            _payments = RazorpayMarketPayments(s)
        else:
            _payments = TestMarketPayments(s)
    return _payments


def set_market_payments(p: MarketPayments | None) -> None:
    """Tests swap the adapter."""
    global _payments
    _payments = p
