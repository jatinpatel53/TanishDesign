"""Razorpay adapter against a mocked Razorpay API: plan created once and reused, payment link,
signed webhooks mapped onto billing events, renewals, failures, cancellation at the provider,
reconciliation, and the settings rules. No real keys and no network."""

import hashlib
import hmac
import json
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.billing.providers import CheckoutPlan, WebhookRejected, set_provider
from app.billing.razorpay import RazorpayProvider, from_paise, to_paise
from app.core.config import Settings, get_settings
from tests.clients import Client
from tests.test_billing import B, _setup

WH = "/api/v1/billing/webhooks/razorpay"
SECRET = "whsec-test-only-not-a-real-secret"


def _settings(**kw: Any) -> Settings:
    base = get_settings().model_dump()
    base.update(
        payment_provider="razorpay",
        razorpay_key_id="rzp_test_FAKEKEY000000",
        razorpay_key_secret="fake-secret-for-tests",
        payment_webhook_secret=SECRET,
    )
    base.update(kw)
    for k in ("app_secret_key", "database_url", "razorpay_key_secret", "payment_webhook_secret"):
        v = base.get(k)
        if v is not None and hasattr(v, "get_secret_value"):
            base[k] = v.get_secret_value()
    return Settings(**base)


class FakeRazorpay:
    """Just enough of the Razorpay API for the adapter."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.plans: dict[str, dict[str, Any]] = {}
        self.subs: dict[str, dict[str, Any]] = {}
        self.payments: list[dict[str, Any]] = []
        self.down = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"].startswith("Basic ")
        if self.down:
            raise httpx.ConnectError("down")
        body = json.loads(req.content) if req.content else {}
        path = req.url.path.removeprefix("/v1")
        self.calls.append((req.method, path, body))
        if req.method == "POST" and path == "/plans":
            pid = f"plan_{uuid.uuid4().hex[:14]}"
            self.plans[pid] = body
            return httpx.Response(200, json={"id": pid, **body})
        if req.method == "POST" and path == "/subscriptions":
            if body["plan_id"] not in self.plans:
                return httpx.Response(400, json={"error": {"description": "bad plan"}})
            sid = f"sub_{uuid.uuid4().hex[:14]}"
            self.subs[sid] = {**body, "id": sid, "status": "created"}
            return httpx.Response(
                200, json={"id": sid, "status": "created", "short_url": f"https://rzp.io/i/{sid}"}
            )
        if req.method == "POST" and path.endswith("/cancel"):
            sid = path.split("/")[2]
            sub = self.subs.get(sid)
            if sub is None or sub["status"] == "cancelled":
                return httpx.Response(400, json={"error": {"description": "not cancellable"}})
            sub["status"] = "cancelled"
            sub["at_cycle_end"] = body["cancel_at_cycle_end"]
            return httpx.Response(200, json=sub)
        if req.method == "GET" and path == "/payments":
            skip, count = int(req.url.params["skip"]), int(req.url.params["count"])
            items = self.payments[skip : skip + count]
            return httpx.Response(200, json={"entity": "collection", "items": items})
        return httpx.Response(404, json={"error": {"description": "unknown"}})


@pytest.fixture
def rzp() -> Iterator[tuple[RazorpayProvider, FakeRazorpay]]:
    fake = FakeRazorpay()
    p = RazorpayProvider(_settings(), transport=httpx.MockTransport(fake))
    set_provider(p)
    yield p, fake
    set_provider(None)


def _event(event: str, sub: dict[str, Any], pay: dict[str, Any] | None, at: datetime) -> dict:
    payload: dict[str, Any] = {"subscription": {"entity": sub}}
    if pay is not None:
        payload["payment"] = {"entity": pay}
    return {
        "entity": "event",
        "event": event,
        "contains": list(payload),
        "payload": payload,
        "created_at": int(at.timestamp()),
    }


def _send(cl: Client, ev: dict, event_id: str, secret: str = SECRET) -> httpx.Response:
    raw = json.dumps(ev).encode()
    sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return cl.c.post(
        WH,
        content=raw,
        headers={
            "X-Razorpay-Signature": sig,
            "X-Razorpay-Event-Id": event_id,
            "Content-Type": "application/json",
        },
    )


def _charged(sid: str, ref: str, n: int, start: datetime, amount: int = 249900) -> dict:
    end = start + timedelta(days=30)
    return _event(
        "subscription.charged",
        {
            "id": sid,
            "status": "active",
            "paid_count": n,
            "current_start": int(start.timestamp()),
            "current_end": int(end.timestamp()),
            "notes": {"subscription_ref": ref},
        },
        {"id": f"pay_{n}{sid[-6:]}", "amount": amount, "currency": "INR", "status": "captured"},
        datetime.now(UTC),
    )


def test_money_and_settings_rules() -> None:
    assert to_paise(Decimal("2499.00")) == 249900
    assert from_paise(249900) == Decimal("2499.00")
    with pytest.raises(ValueError):
        to_paise(Decimal("1.005"))
    with pytest.raises(ValidationError, match="RAZORPAY_KEY_SECRET"):
        _settings(razorpay_key_secret=None)
    with pytest.raises(ValidationError, match="PAYMENT_WEBHOOK_SECRET"):
        _settings(payment_webhook_secret=None)
    with pytest.raises(ValidationError, match="live keys"):
        _settings(razorpay_key_id="rzp_live_X")
    assert _settings().payment_provider == "razorpay"


def test_webhook_signature_age_and_mapping() -> None:
    p = RazorpayProvider(_settings(), transport=httpx.MockTransport(FakeRazorpay()))
    now = datetime.now(UTC)
    ev = _charged("sub_abc123", "ref-1", 1, now)
    raw = json.dumps(ev).encode()
    sig = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    n = p.verify_webhook({"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": "evt_1"}, raw, now)
    assert (n.type, n.amount, n.currency_code, n.subscription_ref) == (
        "checkout.completed",
        Decimal("2499.00"),
        "INR",
        "ref-1",
    )
    assert n.period_end is not None and n.period_start is not None
    with pytest.raises(WebhookRejected) as e:
        p.verify_webhook({"X-Razorpay-Signature": "0" * 64, "X-Razorpay-Event-Id": "e"}, raw, now)
    assert e.value.code == "signature_invalid"
    with pytest.raises(WebhookRejected) as e:
        p.verify_webhook({"X-Razorpay-Signature": sig}, raw, now)
    assert e.value.code == "payload_invalid"
    with pytest.raises(WebhookRejected) as e:
        p.verify_webhook(
            {"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": "e"}, raw, now + timedelta(days=4)
        )
    assert e.value.code == "signature_expired"
    # Retries within a day are still accepted.
    p.verify_webhook(
        {"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": "e"}, raw, now + timedelta(hours=20)
    )
    for event, want in (
        ("subscription.pending", "invoice.payment_failed"),
        ("subscription.halted", "invoice.payment_failed"),
        ("subscription.cancelled", "subscription.cancelled"),
        ("subscription.completed", "subscription.cancelled"),
        ("subscription.activated", "razorpay.subscription.activated"),
    ):
        raw = json.dumps(_event(event, {"id": "sub_x"}, None, now)).encode()
        sig = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
        h = {"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": event}
        assert p.verify_webhook(h, raw, now).type == want


def test_checkout_plan_reused_and_provider_down() -> None:
    fake = FakeRazorpay()
    p = RazorpayProvider(_settings(), transport=httpx.MockTransport(fake))
    plan = CheckoutPlan(
        id=uuid.uuid4(),
        code="pro",
        name="Pro",
        amount=Decimal("2499.00"),
        currency_code="INR",
        interval="month",
    )
    co = p.create_checkout(subscription_id=uuid.uuid4(), plan=plan, return_url="x")
    assert co.url.startswith("https://rzp.io/") and co.provider_plan_id
    made = fake.plans[co.provider_plan_id]
    assert made["period"] == "monthly" and made["item"]["amount"] == 249900
    again = p.create_checkout(
        subscription_id=uuid.uuid4(),
        plan=CheckoutPlan(**{**plan.__dict__, "provider_plan_id": co.provider_plan_id}),
        return_url="x",
    )
    assert again.provider_plan_id is None and len(fake.plans) == 1


@pytest.mark.db
def test_razorpay_subscription_lifecycle(
    new_client: Callable[[], Client],
    clean_db: str,
    rzp: tuple[RazorpayProvider, FakeRazorpay],
) -> None:
    p, fake = rzp
    s = _setup(new_client, clean_db)
    owner = s["owner"]

    # Choosing a paid plan returns Razorpay's hosted payment link; the Razorpay plan is made once.
    r = owner.post(f"{B}/subscribe", {"plan_code": "pro"})
    assert r.status_code == 200, r.text
    url = r.json()["checkout_url"]
    assert url.startswith("https://rzp.io/i/sub_")
    first_sid = url.rsplit("/", 1)[1]
    r = owner.post(f"{B}/subscribe", {"plan_code": "pro"})  # starts again: old link is stopped
    sid = r.json()["checkout_url"].rsplit("/", 1)[1]
    assert fake.subs[first_sid]["status"] == "cancelled" and len(fake.plans) == 1
    with create_engine(clean_db).begin() as c:
        ref = str(
            c.execute(
                text("SELECT id FROM subscriptions WHERE provider_subscription_id = :s"), {"s": sid}
            ).scalar_one()
        )
        assert c.execute(text("SELECT count(*) FROM provider_plans")).scalar_one() == 1
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(text("DELETE FROM provider_plans"))

    # A bad signature is refused; the first charge starts the plan; a retry is a duplicate.
    start = datetime.now(UTC)
    assert _send(owner, _charged(sid, ref, 1, start), "evt_1", "wrong").status_code == 400
    first = _charged(sid, ref, 1, start)  # redelivery must send the identical body
    r = _send(owner, first, "evt_1")
    assert r.json() == {"status": "processed", "event_id": "evt_1"}, r.text
    assert _send(owner, first, "evt_1").json()["status"] == "duplicate"
    b = owner.get(B).json()
    assert b["subscription"]["status"] == "active" and b["plan"]["code"] == "pro"
    assert b["provider"] == "razorpay" and b["test_mode"] is False

    # Renewal moves the period on; a failed renewal (no payment attached) is past due.
    r = _send(owner, _charged(sid, ref, 2, start + timedelta(days=30)), "evt_2")
    assert r.json()["status"] == "processed"
    pend = _event("subscription.pending", {"id": sid}, None, datetime.now(UTC))
    assert _send(owner, pend, "evt_3").json()["status"] == "processed"
    assert owner.get(B).json()["subscription"]["status"] == "past_due"
    r = _send(owner, _charged(sid, ref, 3, start + timedelta(days=60)), "evt_4")
    assert owner.get(B).json()["subscription"]["status"] == "active"

    # Reconciliation reads Razorpay's payments (subscription invoices only).
    fake.payments = [
        {
            "id": f"pay_{n}{sid[-6:]}",
            "amount": 249900,
            "currency": "INR",
            "status": "captured",
            "invoice_id": f"inv_{n}",
        }
        for n in (1, 2, 3)
    ] + [{"id": "pay_shop", "amount": 100, "currency": "INR", "status": "captured"}]
    rec = s["staff"].get("/api/v1/platform/billing/reconcile").json()
    assert rec["ok"] is True and rec["checked"] == 3, rec

    # Cancelling stops charges at Razorpay at the end of the cycle; access lasts until then.
    sub = owner.get(B).json()["subscription"]
    fake.down = True
    r = owner.post(f"{B}/cancel", {"lock_version": sub["lock_version"]})
    assert r.status_code == 502 and r.json()["code"] == "payment_provider_unavailable"
    fake.down = False
    r = owner.post(f"{B}/cancel", {"lock_version": sub["lock_version"]})
    assert r.status_code == 200, r.text
    assert fake.subs[sid]["status"] == "cancelled" and fake.subs[sid]["at_cycle_end"] == 1
    assert r.json()["subscription"]["cancel_at_period_end"] is True
    done = _event("subscription.cancelled", {"id": sid}, None, datetime.now(UTC))
    assert _send(owner, done, "evt_5").json()["status"] == "processed"
    b = owner.get(B).json()
    assert b["subscription"] is None and b["plan"]["code"] == "free"
