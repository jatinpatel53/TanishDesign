"""Razorpay marketplace adapter: Payment Links to collect, Route transfers to pay suppliers.

- Collect: POST /payment_links with our order id in notes.market_order_ref. The company pays on
  Razorpay's hosted page; links are captured automatically.
- Webhooks (a second webhook URL in the Razorpay dashboard, same secret as billing):
      payment_link.paid                       -> payment.paid
      payment_link.expired / .cancelled       -> payment.expired
      anything else                           -> stored and ignored ("razorpay.<event>")
- Pay out: POST /payments/{id}/transfers to the supplier's Route linked account (acc_...),
  only after the company confirms delivery (or the auto-release period passes).
- Refund: POST /payments/{id}/refund, only before a transfer was made.

Route must be activated on the Razorpay account, and each supplier's linked account created
(with its KYC and bank details) in the Razorpay dashboard; the platform only stores its acc_ id.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

import httpx

from app.billing.providers import ProviderUnavailable, WebhookRejected
from app.billing.razorpay import RazorpayProvider, entity, from_paise, to_paise, verify_delivery
from app.core.config import Settings
from app.market.payments import MarketEvent, PaymentLink


@dataclass
class RazorpayMarketPayments:
    settings: Settings
    transport: httpx.BaseTransport | None = None  # tests inject a mock transport
    name: str = "razorpay"
    _api: RazorpayProvider | None = field(default=None, repr=False)

    def _rp(self) -> RazorpayProvider:
        if self._api is None:
            self._api = RazorpayProvider(self.settings, transport=self.transport)
        return self._api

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
        made = self._rp().call(
            "POST",
            "/payment_links",
            json={
                "amount": to_paise(amount),
                "currency": "INR",
                "accept_partial": False,
                "expire_by": int(expires_at.timestamp()),
                "reference_id": f"MO-{number}",
                "description": f"Tanish Solar Design marketplace order MO-{number}",
                "customer": {"name": customer_name[:100], "email": customer_email},
                "notify": {"sms": False, "email": True},
                "reminder_enable": False,
                "notes": {"market_order_ref": str(order_id)},
                "callback_url": return_url,
                "callback_method": "get",
            },
        )
        if not made.get("id") or not made.get("short_url"):
            raise ProviderUnavailable("Razorpay did not return a payment link")
        return PaymentLink(str(made["id"]), str(made["short_url"]))

    def cancel_link(self, link_id: str) -> None:
        try:
            self._rp().call("POST", f"/payment_links/{link_id}/cancel")
        except ProviderUnavailable as e:
            if e.status == 400:  # already paid, expired or cancelled
                return
            raise

    def transfer(
        self, *, payment_id: str, account_id: str, amount: Decimal, order_id: uuid.UUID
    ) -> str:
        res = self._rp().call(
            "POST",
            f"/payments/{payment_id}/transfers",
            json={
                "transfers": [
                    {
                        "account": account_id,
                        "amount": to_paise(amount),
                        "currency": "INR",
                        "notes": {"market_order_ref": str(order_id)},
                        "on_hold": False,
                    }
                ]
            },
        )
        items = res.get("items") or []
        tid = items[0].get("id") if items and isinstance(items[0], dict) else None
        if not tid:
            raise ProviderUnavailable("Razorpay did not confirm the transfer")
        return str(tid)

    def refund(self, *, payment_id: str, amount: Decimal, order_id: uuid.UUID) -> str:
        res = self._rp().call(
            "POST",
            f"/payments/{payment_id}/refund",
            json={"amount": to_paise(amount), "notes": {"market_order_ref": str(order_id)}},
        )
        if not res.get("id"):
            raise ProviderUnavailable("Razorpay did not confirm the refund")
        return str(res["id"])

    def verify_webhook(self, headers: dict[str, str], body: bytes, now: datetime) -> MarketEvent:
        d = verify_delivery(self.settings, headers, body, now)
        link = entity(d.payload, "payment_link")
        pay = entity(d.payload, "payment")
        notes = link.get("notes") if isinstance(link.get("notes"), dict) else {}
        etype = f"razorpay.{d.event}"
        if d.event == "payment_link.paid":
            etype = "payment.paid"
        elif d.event in ("payment_link.expired", "payment_link.cancelled"):
            etype = "payment.expired"
        try:
            amount = from_paise(pay["amount"]) if pay.get("amount") is not None else None
        except (ValueError, TypeError) as e:
            raise WebhookRejected("payload_invalid", "Payment amount is not valid") from e
        currency = pay.get("currency")
        return MarketEvent(
            event_id=d.event_id,
            type=etype,
            signed_at=d.signed_at,
            payload=d.body,
            order_ref=(notes or {}).get("market_order_ref"),
            link_id=link.get("id"),
            payment_id=pay.get("id"),
            amount=amount,
            currency_code=str(currency).upper() if currency else None,
        )
