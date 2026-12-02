"""Billing: plans, limits enforced on the server, subscriptions, signed webhooks handled once,
replay protection, reconciliation and the database guards."""

import json
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.billing import service
from app.billing.providers import ProviderPayment, TestProvider, set_provider
from app.core.config import Settings, get_settings
from app.main import app
from tests.clients import Client, invite, signup
from tests.test_design import _project

B = "/api/v1/organization/billing"
PL = "/api/v1/platform"
WH = "/api/v1/billing/webhooks/test"


@pytest.fixture
def provider() -> Iterator[TestProvider]:
    p = TestProvider(get_settings())
    set_provider(p)
    yield p
    set_provider(None)


def _make_admin(db_url: str, cl: Client) -> None:
    uid = cl.me()["user"]["id"]
    with create_engine(db_url).begin() as c:
        c.execute(
            text("INSERT INTO platform_admins (user_id, role) VALUES (:u, 'platform_owner')"),
            {"u": uid},
        )


def _plan(admin: Client, code: str, price: str, **extra: object) -> dict:
    body = {
        "code": code,
        "name": code.title(),
        "currency_code": "INR",
        "price_amount": price,
        "billing_interval": "month",
        **extra,
    }
    r = admin.post(f"{PL}/plans", body)
    assert r.status_code == 201, r.text
    r = admin.patch(f"{PL}/plans/{r.json()['id']}", {"status": "active"})
    assert r.status_code == 200, r.text
    return r.json()


def _setup(new_client: Callable[[], Client], db_url: str) -> dict:
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(db_url, staff)
    free = _plan(
        staff, "free", "0", max_members=2, max_active_projects=1, max_documents_per_month=5
    )
    r = staff.patch(f"{PL}/plans/{free['id']}", {"is_default": True})
    assert r.status_code == 200 and r.json()["is_default"]
    pro = _plan(staff, "pro", "2499.00", max_members=10, max_active_projects=50)
    owner = signup(new_client, "owner@example.com", "Sunrise EPC")
    return {"staff": staff, "free": free, "pro": pro, "owner": owner}


def _signed(p: TestProvider, ev: dict, at: datetime | None = None) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(ev).encode()
    return raw, {
        "X-TSDC-Signature": p.sign(raw, at or datetime.now(UTC)),
        "Content-Type": "application/json",
    }


def _post_raw(cl: Client, raw: bytes, headers: dict[str, str]):  # noqa: ANN202
    return cl.c.post(WH, content=raw, headers=headers)


@pytest.mark.db
def test_platform_plans_are_admin_only_and_frozen_once_active(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    s = _setup(new_client, clean_db)
    owner, staff = s["owner"], s["staff"]
    # Not a platform admin: the endpoints do not exist for you.
    assert owner.get(f"{PL}/me").status_code == 404
    assert owner.get(f"{PL}/plans").status_code == 404
    assert owner.post(f"{PL}/plans", {"code": "x"}).status_code in (404, 422)
    assert staff.get(f"{PL}/me").json() == {"platform_admin": True}
    # Draft plans can change; active ones keep price and limits.
    r = staff.post(
        f"{PL}/plans",
        {
            "code": "team",
            "name": "Team",
            "currency_code": "INR",
            "price_amount": "999",
            "billing_interval": "month",
        },
    )
    team = r.json()
    assert (
        staff.patch(f"{PL}/plans/{team['id']}", {"price_amount": "1099"}).json()["price_amount"]
        == "1099.00"
    )
    staff.patch(f"{PL}/plans/{team['id']}", {"status": "active"})
    r = staff.patch(f"{PL}/plans/{team['id']}", {"price_amount": "1"})
    assert r.status_code == 409 and r.json()["code"] == "plan_frozen"
    assert staff.patch(f"{PL}/plans/{team['id']}", {"name": "Team plus"}).status_code == 200
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(text("UPDATE plans SET price_amount = 1 WHERE code = 'team'"))
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(text("DELETE FROM plans WHERE code = 'team'"))
    # The default cannot be retired until another plan is the default.
    r = staff.patch(f"{PL}/plans/{s['free']['id']}", {"status": "retired"})
    assert r.status_code == 409
    assert staff.patch(f"{PL}/plans/{team['id']}", {"is_default": True}).status_code == 200
    plans = {p["code"]: p for p in staff.get(f"{PL}/plans").json()}
    assert plans["team"]["is_default"] and not plans["free"]["is_default"]


@pytest.mark.db
def test_only_one_active_platform_owner_can_exist(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    first = signup(new_client, "first-operator@example.com", "First Operator")
    second = signup(new_client, "second-operator@example.com", "Second Operator")
    _make_admin(clean_db, first)

    original = app.dependency_overrides.get(get_settings)
    app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(
        update={"app_env": "production", "platform_owner_email": "first-operator@example.com"}
    )
    try:
        assert first.get(f"{PL}/me").status_code == 200
        assert second.get(f"{PL}/me").status_code == 404
    finally:
        if original is None:
            app.dependency_overrides.pop(get_settings, None)
        else:
            app.dependency_overrides[get_settings] = original

    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(
            text("INSERT INTO platform_admins (user_id, role) " "VALUES (:u, 'platform_owner')"),
            {"u": second.me()["user"]["id"]},
        )


@pytest.mark.db
def test_limits_are_enforced_on_the_server(new_client: Callable[[], Client], clean_db: str) -> None:
    s = _setup(new_client, clean_db)
    owner = s["owner"]
    b = owner.get(B).json()
    assert b["source"] == "default_plan" and b["plan"]["code"] == "free"
    assert b["limits"]["active_projects"] == {"allowed": 1, "used": 0}
    p1 = _project(owner)
    c = owner.post("/api/v1/customers", {"name": "Second"}).json()
    site = owner.post(f"/api/v1/customers/{c['id']}/sites", {"name": "Roof"}).json()
    r = owner.post("/api/v1/projects", {"site_id": site["id"]})
    assert r.status_code == 402 and r.json()["code"] == "plan_limit_reached"
    assert r.json()["details"] == {
        "limit": "active_projects",
        "allowed": 1,
        "used": 1,
        "plan": "free",
    }
    assert "allows 1 open project." in r.json()["message"]
    # Closing a project frees the slot; reopening while full is refused.
    assert owner.patch(f"/api/v1/projects/{p1['id']}", {"status": "lost"}).status_code == 200
    assert owner.post("/api/v1/projects", {"site_id": site["id"]}).status_code == 201
    r = owner.patch(f"/api/v1/projects/{p1['id']}", {"status": "active"})
    assert r.status_code == 402
    # Members: the owner plus one pending invitation fill a 2-person plan.
    invite(owner, "a@example.com", "engineer")
    r = owner.post("/api/v1/organization/invitations", {"email": "b@example.com", "role": "sales"})
    assert r.status_code == 402 and r.json()["details"]["limit"] == "members"
    # Re-inviting the same person replaces the pending invitation, so it still fits.
    assert (
        owner.post(
            "/api/v1/organization/invitations", {"email": "a@example.com", "role": "sales"}
        ).status_code
        == 201
    )


@pytest.mark.db
def test_paid_plan_checkout_webhooks_and_reconciliation(
    new_client: Callable[[], Client], clean_db: str, provider: TestProvider
) -> None:
    s = _setup(new_client, clean_db)
    owner, staff = s["owner"], s["staff"]
    viewer_url = invite(owner, "v@example.com", "viewer")
    r = owner.post(f"{B}/subscribe", {"plan_code": "pro"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["checkout_url"].endswith(f"?test_checkout={out['billing']['open_checkout']['id']}")
    assert out["billing"]["subscription"] is None  # nothing changes until payment
    sub_id = out["billing"]["open_checkout"]["id"]
    # The stand-in payment page sends a signed webhook through the normal path.
    r = owner.post(f"{B}/test-checkout/{sub_id}", {"outcome": "paid"})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["subscription"]["plan_code"] == "pro" and b["subscription"]["status"] == "active"
    assert b["open_checkout"] is None and b["limits"]["active_projects"]["allowed"] == 50
    assert [p["status"] for p in b["payments"]] == ["captured"]
    assert b["payments"][0]["amount"] == "2499.00"
    assert owner.post(f"{B}/test-checkout/{sub_id}", {"outcome": "paid"}).status_code == 404
    del viewer_url

    # Renewal webhook from the provider, delivered twice: processed once.
    sub = b["subscription"]
    period_end = datetime.fromisoformat(sub["current_period_end"])
    prov_ref = staff.get(f"{PL}/organizations").json()
    ref = next(o for o in prov_ref if o["name"] == "Sunrise EPC")["subscription"]
    assert ref["id"] == sub["id"]
    with create_engine(clean_db).connect() as c:
        psid = c.execute(
            text("SELECT provider_subscription_id FROM subscriptions WHERE id = :i"),
            {"i": sub["id"]},
        ).scalar_one()
    renewal = {
        "id": "evt_renew_1",
        "type": "invoice.paid",
        "data": {
            "provider_subscription_id": psid,
            "payment_id": "pay_renew_1",
            "amount": "2499.00",
            "currency_code": "INR",
            "period_start": period_end.isoformat(),
            "period_end": (period_end + timedelta(days=30)).isoformat(),
        },
    }
    provider.record_payment(ProviderPayment("pay_renew_1", "captured", Decimal("2499.00"), "INR"))
    raw, h = _signed(provider, renewal)
    anon = new_client()
    r1 = _post_raw(anon, raw, h)
    r2 = _post_raw(anon, raw, h)
    assert r1.status_code == 200 and r1.json()["status"] == "processed", r1.text
    assert r2.status_code == 200 and r2.json()["status"] == "duplicate"
    b = owner.get(B).json()
    assert len(b["payments"]) == 2
    assert datetime.fromisoformat(
        b["subscription"]["current_period_end"]
    ) == period_end + timedelta(days=30)

    # Moving to the free plan mid-period is refused: cancel instead, and it ends at period end.
    r = owner.post(f"{B}/subscribe", {"plan_code": "free"})
    assert r.status_code == 409 and r.json()["code"] == "downgrade_at_period_end"

    # Replay protection and signature checks. Nothing is stored for rejected deliveries.
    r = _post_raw(anon, raw, {**h, "X-TSDC-Signature": h["X-TSDC-Signature"][:-2] + "00"})
    assert r.status_code == 400 and r.json()["code"] == "signature_invalid"
    r = _post_raw(anon, raw, {"Content-Type": "application/json"})
    assert r.json()["code"] == "signature_missing"
    old_raw, old_h = _signed(
        provider, {**renewal, "id": "evt_old"}, datetime.now(UTC) - timedelta(hours=1)
    )
    r = _post_raw(anon, old_raw, old_h)
    assert r.status_code == 400 and r.json()["code"] == "signature_expired"
    tampered = {**renewal, "data": {**renewal["data"], "amount": "1.00"}}
    raw3, h3 = _signed(provider, tampered)
    r = _post_raw(anon, raw3, h3)
    assert r.status_code == 400 and r.json()["code"] == "event_id_reused"
    events = staff.get(f"{PL}/payment-events").json()
    assert {e["provider_event_id"] for e in events} >= {"evt_renew_1"}
    assert "evt_old" not in {e["provider_event_id"] for e in events}

    # Reconciliation: matches, then reports a payment only the provider knows about.
    rec = staff.get(f"{PL}/billing/reconcile").json()
    assert rec["ok"] and rec["checked"] == 2, rec
    provider.record_payment(ProviderPayment("pay_ghost", "captured", Decimal("2499.00"), "INR"))
    rec = staff.get(f"{PL}/billing/reconcile").json()
    assert not rec["ok"] and rec["missing_locally"] == ["pay_ghost"]

    # A failed renewal puts the subscription past due; limits stay during the grace period.
    fail = {
        "id": "evt_fail_1",
        "type": "invoice.payment_failed",
        "data": {
            "provider_subscription_id": psid,
            "payment_id": "pay_fail_1",
            "amount": "2499.00",
            "currency_code": "INR",
            "reason": "card_declined",
        },
    }
    raw4, h4 = _signed(provider, fail)
    assert _post_raw(anon, raw4, h4).json()["status"] == "processed"
    b = owner.get(B).json()
    assert b["subscription"]["status"] == "past_due" and b["plan"]["code"] == "pro"
    # Events for unknown subscriptions are stored and ignored, not errors.
    raw5, h5 = _signed(
        provider,
        {"id": "evt_x", "type": "invoice.paid", "data": {"provider_subscription_id": "nope"}},
    )
    assert _post_raw(anon, raw5, h5).json()["status"] == "ignored"

    # Viewers see limits but not payments; they cannot change the plan.
    from tests.clients import join

    v = join(new_client, invite(owner, "v2@example.com", "viewer"), "Viewer")
    vb = v.get(B).json()
    assert vb["payments"] is None and vb["plan"]["code"] == "pro"
    assert v.post(f"{B}/subscribe", {"plan_code": "free"}).status_code == 403

    # Database guards: payments and stored events cannot be rewritten or deleted.
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(text("UPDATE payments SET amount = 1 WHERE provider_payment_id = 'pay_renew_1'"))
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(text("DELETE FROM payments"))
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(
            text(
                "UPDATE payment_events SET payload = '{}'::jsonb"
                " WHERE provider_event_id = 'evt_renew_1'"
            )
        )
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(
            text(
                "UPDATE payment_events SET outcome = 'failed'"
                " WHERE provider_event_id = 'evt_renew_1'"
            )
        )


@pytest.mark.db
def test_trial_cancel_sweep_and_grant(
    new_client: Callable[[], Client], clean_db: str, provider: TestProvider
) -> None:
    s = _setup(new_client, clean_db)
    owner, staff = s["owner"], s["staff"]
    _plan(staff, "studio", "4999", trial_days=14, max_active_projects=20)
    assert owner.get(B).json()["trial_available"] is True
    b = owner.post(f"{B}/subscribe", {"plan_code": "studio"}).json()
    assert b["checkout_url"] is None
    sub = b["billing"]["subscription"]
    assert sub["status"] == "trialing" and sub["plan_code"] == "studio"
    assert b["billing"]["trial_available"] is False
    # Only one trial per company: choosing another trial plan later needs payment.
    _plan(staff, "studio-y", "49990", trial_days=14)
    r = owner.post(f"{B}/subscribe", {"plan_code": "studio-y"}).json()
    assert r["checkout_url"] and r["billing"]["subscription"]["plan_code"] == "studio"
    assert owner.post(f"{B}/subscribe", {"plan_code": "studio"}).json()["code"] == "already_on_plan"
    # Cancel takes effect at the end of the period.
    r = owner.post(f"{B}/cancel", {"lock_version": sub["lock_version"]})
    assert r.status_code == 200 and r.json()["subscription"]["cancel_at_period_end"]
    assert owner.post(f"{B}/cancel", {"lock_version": sub["lock_version"]}).status_code == 409
    from app.db.session import _session_factory

    with _session_factory()() as db:
        counts = service.sweep(db, datetime.now(UTC) + timedelta(days=15))
    assert counts["cancelled"] == 1 and counts["checkouts_expired"] == 1
    b = owner.get(B).json()
    assert (
        b["source"] == "default_plan" and b["subscription"] is None and b["open_checkout"] is None
    )
    # Ended subscriptions are kept as records and cannot be changed.
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(text("UPDATE subscriptions SET status = 'active' WHERE status = 'cancelled'"))
    # Platform grant (pilot customer): active at once, no payment.
    org_id = owner.me()["active_organization_id"]
    r = staff.post(
        f"{PL}/organizations/{org_id}/subscription",
        {"plan_code": "pro", "days": 90, "note": "Pilot customer"},
    )
    assert r.status_code == 200, r.text
    assert owner.get(B).json()["plan"]["code"] == "pro"
    assert (
        owner.post(
            f"{PL}/organizations/{org_id}/subscription",
            {"plan_code": "pro", "days": 90, "note": "x"},
        ).status_code
        == 404
    )


def test_test_provider_refused_in_production() -> None:
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            app_secret_key="x" * 40,
            database_url="postgresql+psycopg://u:p@db/x",
            gcp_project_id="real-project",
            cors_origins=["https://app.example.com"],
        )


def test_add_interval_clamps_month_end() -> None:
    d = datetime(2026, 1, 31, 10, tzinfo=UTC)
    assert service.add_interval(d, "month") == datetime(2026, 2, 28, 10, tzinfo=UTC)
    assert service.add_interval(d, "year") == datetime(2027, 1, 31, 10, tzinfo=UTC)
    assert uuid.UUID(int=0)  # keeps the uuid import used in type hints elsewhere
