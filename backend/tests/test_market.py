"""Supplier marketplace (ADR-0004): supplier sign-up and approval, private prices, the 3 % margin,
orders paid to the platform and paid out to suppliers, RFQs and private proposals, refunds,
disputes, the daily sweep, the Razorpay adapter and the database guards."""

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
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.market import money
from app.market.payments import TestMarketPayments, set_market_payments
from app.market.razorpay import RazorpayMarketPayments
from app.market.service import sweep
from tests.clients import PASSWORD, Client, signup
from tests.test_billing import _make_admin
from tests.test_razorpay import SECRET, _settings

M = "/api/v1/market"
SUP = f"{M}/supplier"
PM = "/api/v1/platform/market"
DELIVERY = {
    "delivery_address": "Plot 4, GIDC, Vadodara 390010",
    "contact_name": "Store Keeper",
    "contact_phone": "+91 98765 43210",
}


# ---------------------------------------------------------------- helpers
def sql(db: str, q: str, **kw: object) -> Any:
    eng = create_engine(db)
    with eng.begin() as c:
        r = c.execute(text(q), kw)
        v = r.scalar() if r.returns_rows else None
    eng.dispose()
    return v


@pytest.fixture
def pay() -> Iterator[TestMarketPayments]:
    p = TestMarketPayments(get_settings())
    set_market_payments(p)
    yield p
    set_market_payments(None)


def supplier_signup(make: Callable[[], Client], email: str, name: str, gstin: str) -> Client:
    cl = make()
    r = cl.post(
        f"{SUP}/register",
        {
            "email": email,
            "full_name": "Seller " + name,
            "password": PASSWORD,
            "organization_name": name,
            "legal_name": name + " Pvt Ltd",
            "gstin": gstin,
            "contact_phone": "+91 99999 00000",
            "address": "Ahmedabad, Gujarat",
        },
    )
    assert r.status_code == 201, r.text
    return cl


def product(db: str, model: str = "Global 600") -> str:
    cat = sql(db, "SELECT id FROM product_categories WHERE code = 'pv_module'")
    return str(
        sql(
            db,
            "INSERT INTO products (category_id, model, hsn_code, lifecycle_status) "
            "VALUES (:c, :m, '85414300', 'active') RETURNING id",
            c=cat,
            m=model,
        )
    )


class World:
    def __init__(self, make: Callable[[], Client], db: str) -> None:
        self.db = db
        self.owner = signup(make, "ops@example.com", "Platform Ops")
        _make_admin(db, self.owner)
        self.company = signup(make, "buyer@example.com", "Sunrise EPC")
        self.rival_company = signup(make, "other@example.com", "Other EPC")
        self.a = supplier_signup(make, "a@example.com", "Alpha Solar", "24AAAAA0000A1Z5")
        self.b = supplier_signup(make, "b@example.com", "Beta Solar", "27BBBBB0000B1Z5")
        self.a_id = self.a.me()["active_organization_id"]
        self.b_id = self.b.me()["active_organization_id"]
        self.product = product(db)

    def approve(self, org_id: str) -> None:
        r = self.owner.patch(f"{PM}/suppliers/{org_id}", {"status": "approved"})
        assert r.status_code == 200, r.text

    def listing(self, who: Client, price: str, gst: int = 500, **kw: object) -> dict:
        body = {"product_id": self.product, "unit_price": price, "gst_rate_bps": gst, **kw}
        r = who.post(f"{SUP}/listings", body)
        assert r.status_code == 201, r.text
        return r.json()

    def order(self, listing_id: str, supplier_id: str, qty: str = "10") -> dict:
        body = {
            "supplier_id": supplier_id,
            "items": [{"listing_id": listing_id, "quantity": qty}],
            **DELIVERY,
        }
        r = self.company.post(f"{M}/orders", body)
        assert r.status_code == 201, r.text
        return r.json()

    def pay(self, order_id: str) -> dict:
        r = self.company.post(f"{M}/orders/{order_id}/test-pay", {"outcome": "paid"})
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def world(new_client: Callable[[], Client], clean_db: str, pay: TestMarketPayments) -> World:
    return World(new_client, clean_db)


# ---------------------------------------------------------------- pure money
def test_amounts_add_up_and_round_to_the_paisa() -> None:
    r = money.Rates(300, 1800, 50, 10)
    a = money.order_amounts([money.LineIn(Decimal(10), Decimal("1000.00"), 500)], r)
    assert a.goods_amount == Decimal("10000.00") and a.goods_gst == Decimal("500.00")
    assert a.fee_amount == Decimal("300.00") and a.fee_gst == Decimal("54.00")
    assert a.total_amount == Decimal("10854.00")
    assert (a.tcs_amount, a.tds_amount) == (Decimal("50.00"), Decimal("10.00"))
    assert a.payout_amount == Decimal("10440.00")
    assert a.buyer_subtotal == Decimal("10300.00") and a.buyer_gst == Decimal("554.00")
    assert money.buyer_unit_price(Decimal("1000.00"), 300) == Decimal("1030.00")
    # Awkward numbers still satisfy the identities the database checks.
    odd = money.order_amounts(
        [
            money.LineIn(Decimal("3.333"), Decimal("17.17"), 1800),
            money.LineIn(Decimal("7"), Decimal("0.01"), 500),
        ],
        r,
    )
    assert odd.total_amount == odd.goods_amount + odd.goods_gst + odd.fee_amount + odd.fee_gst
    assert odd.payout_amount == odd.goods_amount + odd.goods_gst - odd.tcs_amount - odd.tds_amount
    for v in (odd.goods_amount, odd.fee_amount, odd.fee_gst, odd.tcs_amount):
        assert v == v.quantize(Decimal("0.01"))


# ---------------------------------------------------------------- accounts
@pytest.mark.db
def test_supplier_signs_up_and_waits_for_approval(world: World, new_client: Callable) -> None:
    me = world.a.me()
    assert me["memberships"][0]["organization_kind"] == "supplier"
    assert world.company.me()["memberships"][0]["organization_kind"] == "company"
    prof = world.a.get(f"{SUP}/profile").json()
    assert prof["status"] == "pending" and prof["gstin"] == "24AAAAA0000A1Z5"
    assert prof["payout_ready"] is False
    # Not approved yet: nothing can be sold.
    body = {"product_id": world.product, "unit_price": "100", "gst_rate_bps": 500}
    r = world.a.post(f"{SUP}/listings", body)
    assert r.status_code == 409 and r.json()["code"] == "supplier_not_approved"
    # One supplier account per GSTIN.
    r = new_client().post(
        f"{SUP}/register",
        {
            "email": "dup@example.com",
            "full_name": "Dup",
            "password": PASSWORD,
            "organization_name": "Dup Solar",
            "legal_name": "Dup",
            "gstin": "24aaaaa0000a1z5",
            "contact_phone": "+91 99999 00001",
            "address": "Surat",
        },
    )
    assert r.status_code == 409 and r.json()["code"] == "gstin_taken"
    # Supplier accounts cannot use company tools, and companies cannot use supplier tools.
    r = world.a.get("/api/v1/projects")
    assert r.status_code == 403 and r.json()["code"] == "company_only"
    assert world.a.get(f"{M}/listings").status_code == 403
    assert world.a.get("/api/v1/organization/members").status_code == 200
    r = world.company.get(f"{SUP}/profile")
    assert r.status_code == 403 and r.json()["code"] == "supplier_only"
    # Only the platform owner reviews suppliers; everyone else gets 404.
    assert world.company.get(f"{PM}/suppliers").status_code == 404
    assert world.a.patch(f"{PM}/suppliers/{world.a_id}", {"status": "approved"}).status_code == 404
    r = world.owner.patch(f"{PM}/suppliers/{world.a_id}", {"status": "rejected"})
    assert r.status_code == 422  # a rejection must say why
    r = world.owner.patch(f"{PM}/suppliers/{world.a_id}", {"status": "rejected", "note": "GSTIN"})
    assert r.json()["status"] == "rejected"
    # Fixing the profile sends it back for review.
    r = world.a.patch(f"{SUP}/profile", {"address": "Gandhinagar, Gujarat"})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    world.approve(world.a_id)
    assert world.a.get(f"{SUP}/profile").json()["status"] == "approved"
    assert world.a.post(f"{SUP}/listings", body).status_code == 201
    # After approval the GSTIN is locked.
    r = world.a.patch(f"{SUP}/profile", {"gstin": "24ZZZZZ0000Z1Z5"})
    assert r.status_code == 409 and r.json()["code"] == "gstin_locked"


# ---------------------------------------------------------------- privacy of prices
@pytest.mark.db
def test_companies_see_one_price_and_suppliers_never_see_each_other(world: World) -> None:
    world.approve(world.a_id)
    world.approve(world.b_id)
    la = world.listing(world.a, "1000.00")
    lb = world.listing(world.b, "950.00")
    page = world.company.get(f"{M}/listings").json()["items"]
    prices = {x["supplier"]["name"]: x["price"] for x in page}
    assert prices == {"Alpha Solar": "1030.00", "Beta Solar": "978.50"}  # 3 % included
    raw = json.dumps(page)
    assert "unit_price" not in raw and "1000.00" not in raw and "950.00" not in raw
    # Each supplier sees only its own listing; the other's is 404 to it.
    mine = world.a.get(f"{SUP}/listings").json()
    assert [x["id"] for x in mine] == [la["id"]] and mine[0]["unit_price"] == "1000.00"
    assert world.a.patch(f"{SUP}/listings/{lb['id']}", {"unit_price": "1"}).status_code == 404
    # A supplier cannot browse the company marketplace to read rivals' prices.
    assert world.b.get(f"{M}/listings").status_code == 403
    assert world.b.get(f"{M}/suppliers").status_code == 403
    # Paused listings and unapproved suppliers disappear from the marketplace.
    world.a.patch(f"{SUP}/listings/{la['id']}", {"status": "paused"})
    world.owner.patch(f"{PM}/suppliers/{world.b_id}", {"status": "suspended", "note": "KYC"})
    assert world.company.get(f"{M}/listings").json()["items"] == []
    # Unknown fields such as supplier_id are refused, never trusted.
    body = {"product_id": world.product, "unit_price": "5", "gst_rate_bps": 0}
    r = world.a.post(f"{SUP}/listings", {**body, "supplier_id": world.b_id})
    assert r.status_code == 422


@pytest.mark.db
def test_margin_change_applies_to_new_orders_only(world: World) -> None:
    world.approve(world.a_id)
    la = world.listing(world.a, "1000.00")
    first = world.order(la["id"], world.a_id, "1")
    assert first["total"] == "1085.40"  # 1000 + 5 % GST + 3 % fee + 18 % GST on the fee
    assert world.company.put(f"{PM}/settings", {}).status_code == 404
    s = world.owner.get(f"{PM}/settings").json()
    r = world.owner.put(
        f"{PM}/settings", {**{k: s[k] for k in s if k != "updated_at"}, "commission_bps": 500}
    )
    assert r.status_code == 200 and r.json()["commission_bps"] == 500
    assert world.company.get(f"{M}/listings").json()["items"][0]["price"] == "1050.00"
    assert world.company.get(f"{M}/orders/{first['id']}").json()["total"] == "1085.40"


# ---------------------------------------------------------------- the money flow
@pytest.mark.db
def test_order_is_paid_held_then_paid_out_after_delivery(
    world: World, pay: TestMarketPayments, new_client: Callable
) -> None:
    world.approve(world.a_id)
    world.approve(world.b_id)
    la = world.listing(world.a, "1000.00", min_order_qty="5")
    body = {"supplier_id": world.a_id, "items": [{"listing_id": la["id"], "quantity": "2"}]}
    r = world.company.post(f"{M}/orders", {**body, **DELIVERY})
    assert r.status_code == 422 and r.json()["code"] == "below_minimum"
    o = world.order(la["id"], world.a_id)
    assert o["status"] == "awaiting_payment" and o["payment_url"]
    assert (o["subtotal"], o["gst"], o["total"]) == ("10300.00", "554.00", "10854.00")
    assert o["lines"][0]["price"] == "1030.00" and o["lines"][0]["amount"] == "10300.00"
    assert not {"goods_amount", "fee_amount", "payout_amount", "unit_price"} & set(
        json.dumps(o).replace('"', " ").split()
    )
    # Unpaid orders are not shown to the supplier.
    assert world.a.get(f"{SUP}/orders").json() == []
    assert world.a.get(f"{SUP}/orders/{o['id']}").status_code == 404

    o = world.pay(o["id"])
    assert o["status"] == "paid" and o["payment_url"] is None
    so = world.a.get(f"{SUP}/orders/{o['id']}").json()
    assert so["buyer"]["name"] == "Sunrise EPC"
    assert (so["goods_amount"], so["goods_gst"]) == ("10000.00", "500.00")
    assert (so["tcs_amount"], so["tds_amount"], so["payout_amount"]) == (
        "50.00",
        "10.00",
        "10440.00",
    )
    assert "total" not in so and "fee_amount" not in so and "subtotal" not in so
    # Nobody else can see or touch it.
    assert world.b.get(f"{SUP}/orders/{o['id']}").status_code == 404
    assert world.b.post(f"{SUP}/orders/{o['id']}/accept").status_code == 404
    assert world.rival_company.get(f"{M}/orders/{o['id']}").status_code == 404
    assert world.rival_company.post(f"{M}/orders/{o['id']}/confirm-delivery").status_code == 404
    # Engineers can look but not buy.
    from tests.clients import invite, join

    eng = join(new_client, invite(world.company, "eng@example.com", "engineer"))
    assert eng.get(f"{M}/orders/{o['id']}").status_code == 200
    r = eng.post(f"{M}/orders", {**body, **DELIVERY})
    assert r.status_code == 403

    assert world.a.post(f"{SUP}/orders/{o['id']}/ship", {}).status_code == 409  # accept first
    assert world.a.post(f"{SUP}/orders/{o['id']}/accept").json()["status"] == "accepted"
    r = world.company.post(f"{M}/orders/{o['id']}/cancel", {"reason": "changed mind"})
    assert r.status_code == 409  # accepted: report a problem instead
    shipped = world.a.post(f"{SUP}/orders/{o['id']}/ship", {"note": "LR 12345, VRL"}).json()
    assert shipped["status"] == "shipped" and shipped["shipment_note"] == "LR 12345, VRL"

    # Delivered, but the supplier has no payout account yet: the money waits.
    done = world.company.post(f"{M}/orders/{o['id']}/confirm-delivery").json()
    assert done["status"] == "delivered" and pay.transfers == []
    po = world.owner.get(f"{PM}/orders?status=delivered").json()[0]
    assert po["settle_error"] and po["fee_amount"] == "300.00" and po["fee_gst"] == "54.00"
    assert world.a.get(f"{SUP}/orders/{o['id']}").json()["payout_note"].startswith("Add your")

    r = world.owner.put(f"{PM}/suppliers/{world.a_id}/payout-account", {"account_id": "acc_ALPHA1"})
    assert r.status_code == 200 and r.json()["payout_account_id"] == "acc_ALPHA1"
    assert world.a.get(f"{SUP}/profile").json()["payout_ready"] is True
    po = world.owner.post(f"{PM}/orders/{o['id']}/release").json()
    assert po["status"] == "settled" and po["transfer_id"] and po["settle_error"] is None
    assert pay.transfers == [
        {
            "id": po["transfer_id"],
            "payment_id": po["payment_id"],
            "account": "acc_ALPHA1",
            "amount": Decimal("10440.00"),
        }
    ]
    s = world.owner.get(f"{PM}/summary").json()
    assert s["margin_30d"] == "300.00" and s["withheld_30d"] == "60.00"
    assert s["sales_30d"] == "10854.00" and s["held_for_suppliers"] == "0"
    assert world.a.get(f"{SUP}/summary").json()["paid_out_30d"] == "10440.00"
    # A settled order cannot be refunded.
    r = world.owner.post(f"{PM}/orders/{o['id']}/refund", {"reason": "x"})
    assert r.status_code == 409


@pytest.mark.db
def test_cancel_refund_dispute_and_duplicate_payments(
    world: World, pay: TestMarketPayments
) -> None:
    world.approve(world.a_id)
    la = world.listing(world.a, "200.00", gst=1800)
    # Cancelled before payment: the link is closed.
    o1 = world.order(la["id"], world.a_id, "1")
    c = world.company.post(f"{M}/orders/{o1['id']}/cancel", {"reason": "wrong qty"}).json()
    assert c["status"] == "cancelled" and pay.links[next(iter(pay.links))]["status"] == "cancelled"
    # ...and a payment that still arrives is refunded at once.
    link = next(k for k, v in pay.links.items() if v["order_ref"] == o1["id"])
    raw = pay.paid_event(link)
    from app.db.session import get_db
    from app.market.service import receive

    db = next(get_db())
    try:
        res = receive(db, pay, {"X-TSDC-Signature": pay.sign(raw, datetime.now(UTC))}, raw)
        assert res.status == "processed"
        again = receive(db, pay, {"X-TSDC-Signature": pay.sign(raw, datetime.now(UTC))}, raw)
        assert again.status == "duplicate"
    finally:
        db.close()
    assert world.company.get(f"{M}/orders/{o1['id']}").json()["status"] == "refunded"
    assert len(pay.refunds) == 1

    # Paid, then cancelled before the supplier accepts: full refund.
    o2 = world.pay(world.order(la["id"], world.a_id, "1")["id"])
    r = world.company.post(f"{M}/orders/{o2['id']}/cancel", {"reason": "found cheaper"}).json()
    assert r["status"] == "refunded"
    assert pay.refunds[-1]["amount"] == Decimal(o2["total"])

    # Supplier declines a paid order: full refund.
    o3 = world.pay(world.order(la["id"], world.a_id, "1")["id"])
    r = world.a.post(f"{SUP}/orders/{o3['id']}/decline", {"reason": "out of stock"}).json()
    assert r["status"] == "refunded" and r["cancel_reason"].startswith("Declined by the supplier")

    # Dispute: money held until the owner decides; refund wins here.
    o4 = world.pay(world.order(la["id"], world.a_id, "1")["id"])
    world.a.post(f"{SUP}/orders/{o4['id']}/accept")
    world.a.post(f"{SUP}/orders/{o4['id']}/ship", {})
    d = world.company.post(f"{M}/orders/{o4['id']}/dispute", {"note": "2 panels cracked"}).json()
    assert d["status"] == "disputed" and d["dispute_note"] == "2 panels cracked"
    assert world.a.get(f"{SUP}/orders/{o4['id']}").json()["status"] == "disputed"
    r = world.owner.post(f"{PM}/orders/{o4['id']}/refund", {"reason": "damaged in transit"})
    assert r.status_code == 200 and r.json()["status"] == "refunded"
    assert pay.transfers == []

    # A payment for the wrong amount is refused and recorded as failed.
    o5 = world.order(la["id"], world.a_id, "1")
    link5 = next(k for k, v in pay.links.items() if v["order_ref"] == o5["id"])
    bad = pay.paid_event(link5, amount=Decimal("1.00"))
    db = next(get_db())
    try:
        with pytest.raises(Exception, match="Paid 1.00"):
            receive(db, pay, {"X-TSDC-Signature": pay.sign(bad, datetime.now(UTC))}, bad)
    finally:
        db.close()
    assert world.company.get(f"{M}/orders/{o5['id']}").json()["status"] == "awaiting_payment"
    # Forged webhooks are refused.
    r = world.company.c.post(
        f"{M}/webhooks/test", content=bad, headers={"X-TSDC-Signature": "t=1,v1=00"}
    )
    assert r.status_code == 400


# ---------------------------------------------------------------- RFQs
@pytest.mark.db
def test_rfq_proposals_stay_private_between_suppliers(
    world: World, new_client: Callable[[], Client]
) -> None:
    world.approve(world.a_id)
    world.approve(world.b_id)
    c = supplier_signup(new_client, "c@example.com", "Gamma Solar", "29CCCCC0000C1Z5")
    c_id = c.me()["active_organization_id"]
    world.approve(c_id)
    p2 = product(world.db, "Inverter 50k")
    closes = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    body = {
        "title": "Rooftop 100 kW, Vadodara",
        "delivery_location": "Vadodara, Gujarat",
        "closes_at": closes,
        "lines": [
            {"product_id": world.product, "quantity": "180"},
            {"product_id": p2, "quantity": "2"},
        ],
        "supplier_ids": [world.a_id, world.b_id],
    }
    assert world.a.post(f"{M}/rfqs", body).status_code == 403
    r = world.company.post(
        f"{M}/rfqs", {**body, "supplier_ids": [world.a_id, "00000000-0000-0000-0000-000000000000"]}
    )
    assert r.status_code == 422
    rfq = world.company.post(f"{M}/rfqs", body).json()
    assert rfq["invited"] == 2 and rfq["status"] == "open"
    l1, l2 = (x["id"] for x in rfq["lines"])

    # Invited suppliers see the request, but not who asked; others get 404.
    seen = world.a.get(f"{SUP}/rfqs").json()
    assert [x["id"] for x in seen] == [rfq["id"]] and "Sunrise" not in json.dumps(seen)
    assert c.get(f"{SUP}/rfqs").json() == []
    assert c.get(f"{SUP}/rfqs/{rfq['id']}").status_code == 404
    assert world.a.get(f"{SUP}/summary").json()["rfqs_to_answer"] == 1

    valid = (datetime.now(UTC) + timedelta(days=10)).date().isoformat()
    pa = {
        "valid_until": valid,
        "lead_time_days": 7,
        "lines": [
            {"rfq_line_id": l1, "unit_price": "11000.00", "gst_rate_bps": 500},
            {"rfq_line_id": l2, "unit_price": "250000.00", "gst_rate_bps": 1800},
        ],
    }
    assert world.a.put(f"{SUP}/rfqs/{rfq['id']}/proposal", pa).status_code == 200
    pb = {
        "valid_until": valid,
        "lines": [{"rfq_line_id": l1, "unit_price": "10500.00", "gst_rate_bps": 500}],
    }
    rb = world.b.put(f"{SUP}/rfqs/{rfq['id']}/proposal", pb)
    assert rb.status_code == 200
    # B sees only its own proposal: nothing of A's prices or that A answered.
    b_view = world.b.get(f"{SUP}/rfqs/{rfq['id']}").json()
    assert b_view["my_proposal"]["lines"][0]["unit_price"] == "10500.00"
    assert "11000" not in json.dumps(b_view) and "250000" not in json.dumps(b_view)
    assert c.put(f"{SUP}/rfqs/{rfq['id']}/proposal", pb).status_code == 404
    # A rival company cannot see the request.
    assert world.rival_company.get(f"{M}/rfqs/{rfq['id']}").status_code == 404

    # The company compares both, at its own prices (3 % included), never the suppliers'.
    detail = world.company.get(f"{M}/rfqs/{rfq['id']}").json()
    by = {p["supplier"]["name"]: p for p in detail["proposals"]}
    assert by["Alpha Solar"]["lines"][0]["price"] == "11330.00"
    assert by["Beta Solar"]["lines"][0]["price"] == "10815.00"
    assert "11000.00" not in json.dumps(detail) and "10500.00" not in json.dumps(detail)

    r = world.company.post(f"{M}/proposals/{by['Alpha Solar']['id']}/accept", DELIVERY)
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["from_rfq"] and len(order["lines"]) == 2
    assert order["total"] == by["Alpha Solar"]["total"]
    detail = world.company.get(f"{M}/rfqs/{rfq['id']}").json()
    assert detail["status"] == "awarded"
    assert {p["supplier"]["name"]: p["status"] for p in detail["proposals"]} == {
        "Alpha Solar": "accepted",
        "Beta Solar": "submitted",
    }
    assert (
        world.company.post(f"{M}/proposals/{by['Alpha Solar']['id']}/accept", DELIVERY).status_code
        == 409
    )
    # The accepted supplier can no longer change its proposal; closing marks the rest lost.
    assert world.a.put(f"{SUP}/rfqs/{rfq['id']}/proposal", pa).status_code == 409
    r = world.company.post(f"{M}/rfqs/{rfq['id']}/cancel")
    assert r.status_code == 409  # it has an order; close it instead
    assert world.company.post(f"{M}/rfqs/{rfq['id']}/close").json()["status"] == "closed"
    assert world.b.get(f"{SUP}/rfqs/{rfq['id']}").json()["my_proposal"]["status"] == "lost"


# ---------------------------------------------------------------- sweep
@pytest.mark.db
def test_sweep_expires_unpaid_and_releases_unconfirmed(
    world: World, pay: TestMarketPayments
) -> None:
    world.approve(world.a_id)
    world.owner.put(f"{PM}/suppliers/{world.a_id}/payout-account", {"account_id": "acc_ALPHA1"})
    la = world.listing(world.a, "100.00")
    unpaid = world.order(la["id"], world.a_id, "1")
    shipped = world.pay(world.order(la["id"], world.a_id, "1")["id"])
    world.a.post(f"{SUP}/orders/{shipped['id']}/accept")
    world.a.post(f"{SUP}/orders/{shipped['id']}/ship", {})
    sql(
        world.db,
        "UPDATE market_orders SET payment_expires_at = now() - interval '1 hour' WHERE id = :i",
        i=unpaid["id"],
    )
    sql(
        world.db,
        "UPDATE market_orders SET shipped_at = now() - interval '8 days' WHERE id = :i",
        i=shipped["id"],
    )
    from app.db.session import get_db

    db = next(get_db())
    try:
        out = sweep(db, pay)
    finally:
        db.close()
    assert out["orders_expired"] == 1 and out["orders_released"] == 1
    assert world.company.get(f"{M}/orders/{unpaid['id']}").json()["status"] == "cancelled"
    assert world.company.get(f"{M}/orders/{shipped['id']}").json()["status"] == "settled"
    assert len(pay.transfers) == 1


# ---------------------------------------------------------------- database guards
@pytest.mark.db
def test_order_amounts_and_lines_are_fixed(world: World) -> None:
    world.approve(world.a_id)
    la = world.listing(world.a, "100.00")
    o = world.order(la["id"], world.a_id, "1")
    with pytest.raises(Exception, match="fixed when it is made"):
        sql(world.db, "UPDATE market_orders SET fee_amount = 0 WHERE id = :i", i=o["id"])
    with pytest.raises(Exception, match="never change"):
        sql(world.db, "UPDATE market_order_lines SET unit_price = 1 WHERE order_id = :i", i=o["id"])
    with pytest.raises(Exception, match="never deleted"):
        sql(world.db, "DELETE FROM market_orders WHERE id = :i", i=o["id"])
    with pytest.raises(Exception, match="kind never changes"):
        sql(world.db, "UPDATE organizations SET kind = 'company' WHERE id = :i", i=world.a_id)


# ---------------------------------------------------------------- Razorpay adapter
def test_razorpay_marketplace_calls_and_webhooks() -> None:
    calls: list[tuple[str, str, dict]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else {}
        calls.append((req.method, req.url.path, body))
        if req.url.path.endswith("/payment_links"):
            return httpx.Response(200, json={"id": "plink_1", "short_url": "https://rzp.io/i/x"})
        if req.url.path.endswith("/transfers"):
            return httpx.Response(200, json={"entity": "collection", "items": [{"id": "trf_1"}]})
        if req.url.path.endswith("/refund"):
            return httpx.Response(200, json={"id": "rfnd_1"})
        return httpx.Response(400, json={"error": {"description": "already paid"}})

    rp = RazorpayMarketPayments(_settings(), transport=httpx.MockTransport(handler))
    oid = uuid.uuid4()
    link = rp.create_link(
        order_id=oid,
        number=1001,
        amount=Decimal("10854.00"),
        customer_name="Store Keeper",
        customer_email="buyer@example.com",
        expires_at=datetime.now(UTC) + timedelta(days=2),
        return_url="https://app.example.com/app/market/orders/x",
    )
    assert link.link_id == "plink_1"
    _, path, body = calls[0]
    assert path.endswith("/payment_links") and body["amount"] == 1085400
    assert body["notes"] == {"market_order_ref": str(oid)} and body["reference_id"] == "MO-1001"
    rp.cancel_link("plink_1")  # 400 = already finished: not an error
    t = rp.transfer(
        payment_id="pay_1", account_id="acc_A", amount=Decimal("10440.00"), order_id=oid
    )
    assert t == "trf_1"
    assert calls[-1][2]["transfers"][0] == {
        "account": "acc_A",
        "amount": 1044000,
        "currency": "INR",
        "notes": {"market_order_ref": str(oid)},
        "on_hold": False,
    }
    assert rp.refund(payment_id="pay_1", amount=Decimal("1.00"), order_id=oid) == "rfnd_1"

    now = datetime.now(UTC)
    ev = {
        "event": "payment_link.paid",
        "created_at": int(now.timestamp()),
        "payload": {
            "payment_link": {"entity": {"id": "plink_1", "notes": {"market_order_ref": str(oid)}}},
            "payment": {"entity": {"id": "pay_1", "amount": 1085400, "currency": "INR"}},
        },
    }
    raw = json.dumps(ev).encode()
    sig = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    got = rp.verify_webhook({"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": "evt_1"}, raw, now)
    assert got.type == "payment.paid" and got.order_ref == str(oid)
    assert got.amount == Decimal("10854.00") and got.payment_id == "pay_1"
    with pytest.raises(Exception, match="does not match"):
        rp.verify_webhook({"X-Razorpay-Signature": "0" * 64, "X-Razorpay-Event-Id": "e"}, raw, now)
