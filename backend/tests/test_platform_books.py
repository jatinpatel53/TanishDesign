"""Platform owner books (Phase 9.5): subscription payments posted as GST invoices and receipts in
the platform's own company books, deferred revenue earned day by day, gateway payouts, failures
retried, and only platform admins can see or change any of it."""

import uuid
from collections.abc import Callable
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text

from app.billing.providers import TestProvider
from tests.clients import Client, signup
from tests.test_accounting import AC, _books
from tests.test_accounting_advanced import _jlines
from tests.test_billing import PL, B, _make_admin, _plan, provider  # noqa: F401 - fixture

BOOKS = f"{PL}/books"
SAC = "998314"
MAY = ("2026-05-01T10:00:00+05:30", "2026-05-01T00:00:00+05:30", "2026-06-01T00:00:00+05:30")


def _pay(
    db: str,
    org: str,
    amount: str,
    *,
    paid: str = MAY[0],
    start: str | None = MAY[1],
    end: str | None = MAY[2],
    status: str = "captured",
    kind: str = "charge",
    currency: str = "INR",
) -> str:
    pid = str(uuid.uuid4())
    with create_engine(db).begin() as c:
        c.execute(
            text(
                "INSERT INTO payments (id, organization_id, provider, provider_payment_id, kind, "
                "status, amount, currency_code, period_start, period_end, paid_at) VALUES "
                "(:id, :o, 'test', :ref, :k, :s, :a, :cur, :ps, :pe, :pa)"
            ),
            {
                "id": pid,
                "o": org,
                "ref": f"pay_{pid[:12]}",
                "k": kind,
                "s": status,
                "a": amount,
                "cur": currency,
                "ps": start,
                "pe": end,
                "pa": paid,
            },
        )
    return pid


def _platform(new_client: Callable[[], Client], db: str) -> tuple[Client, dict[str, str]]:
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(db, staff)
    acc = _books(staff)
    org = staff.me()["active_organization_id"]
    r = staff.put(BOOKS, {"organization_id": org, "gst_rate": "18", "sac_code": SAC})
    assert r.status_code == 200, r.text
    return staff, acc


KA = {
    "legal_name": "Sunrise EPC Private Limited",
    "gstin": "29AABCT1234K1Z5",
    "pan": "AABCT1234K",
    "books_start": "2026-04-01",
}


@pytest.mark.db
def test_payments_post_as_gst_invoices_and_receipts(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    staff, acc = _platform(new_client, clean_db)
    b = staff.get(BOOKS).json()
    assert b["configured"] and b["gst_rate"] == "18.00" and b["sac_code"] == SAC
    assert {k: v["code"] for k, v in b["accounts"].items()} == {
        "deferred_revenue": "2450",
        "subscription_income": "4400",
        "gateway_clearing": "1250",
    }
    assert [a["code"] for a in b["bank_accounts"]] == ["1200"]

    # A Karnataka company that keeps its books here: IGST, its legal name and GSTIN.
    ka = signup(new_client, "ka@example.com", "Sunrise")
    _books(ka, **KA)
    ka_org = ka.me()["active_organization_id"]
    # A Maharashtra company with no books: unregistered customer, CGST and SGST.
    mh = signup(new_client, "mh@example.com", "Bright Solar")
    mh_org = mh.me()["active_organization_id"]
    _pay(clean_db, ka_org, "2499.00")
    _pay(clean_db, mh_org, "999.00", paid="2026-05-10T09:00:00+05:30", start=None, end=None)
    # Not posted: failed, pending, refunds and foreign currency.
    _pay(clean_db, ka_org, "2499.00", status="failed", paid=None)  # type: ignore[arg-type]
    usd = _pay(clean_db, mh_org, "30.00", currency="USD")
    assert staff.get(BOOKS).json()["pending"] == 2

    r = staff.post(f"{BOOKS}/sync")
    assert r.status_code == 200, r.text
    assert r.json() == {"posted": 2, "failed": 0}
    assert staff.post(f"{BOOKS}/sync").json() == {"posted": 0, "failed": 0}  # idempotent

    invs = staff.get(f"{AC}/invoices").json()
    by_name = {i["customer_name"]: i for i in invs}
    ka_inv = staff.get(f"{AC}/invoices/{by_name['Sunrise EPC Private Limited']['id']}").json()
    assert ka_inv["number"] == "INV/2026-27/00001" and ka_inv["invoice_date"] == "2026-05-01"
    assert ka_inv["customer_gstin"] == "29AABCT1234K1Z5" and ka_inv["place_of_supply"] == "29"
    assert (ka_inv["subtotal"], ka_inv["igst"], ka_inv["cgst"], ka_inv["total"]) == (
        "2117.80", "381.20", "0.00", "2499.00",
    )  # fmt: skip
    assert ka_inv["lines"][0]["hsn_sac"] == SAC
    assert ka_inv["paid"] == "2499.00" and ka_inv["balance"] == "0.00"
    assert _jlines(staff, ka_inv["journal_entry_id"]) == {
        "1300": ("2499.00", "0.00"),
        "2450": ("0.00", "2117.80"),
        "2220": ("0.00", "381.20"),
    }
    mh_inv = staff.get(f"{AC}/invoices/{by_name['Bright Solar']['id']}").json()
    assert mh_inv["customer_gstin"] is None and mh_inv["place_of_supply"] == "27"
    assert (mh_inv["subtotal"], mh_inv["cgst"], mh_inv["sgst"], mh_inv["round_off"]) == (
        "846.61", "76.19", "76.19", "0.01",
    )  # fmt: skip
    assert mh_inv["total"] == "999.00"

    b = staff.get(BOOKS).json()
    assert (b["posted"], b["failed"], b["pending"]) == (2, 0, 0)
    assert b["clearing_balance"] == "3498.00"
    assert b["deferred_balance"] == "2964.41"  # 2117.80 + 846.61

    # Revenue: May 1-31 straight line; the no-period payment is earned on its date.
    r = staff.post(f"{BOOKS}/recognise", {"through": "2026-05-15"})
    assert r.status_code == 200, r.text
    # 2117.80 x 15/31 = 1024.74, plus 846.61
    assert r.json()["amount"] == "1871.35" and r.json()["invoices"] == 2
    assert staff.post(f"{BOOKS}/recognise", {"through": "2026-05-15"}).json()["amount"] == "0.00"
    r = staff.post(f"{BOOKS}/recognise", {"through": "2026-06-30"}).json()
    assert r["amount"] == "1093.06" and r["invoices"] == 1
    assert _jlines(staff, r["journal_entry_id"]) == {
        "2450": ("1093.06", "0.00"),
        "4400": ("0.00", "1093.06"),
    }
    assert staff.get(BOOKS).json()["deferred_balance"] == "0.00"
    r = staff.post(f"{BOOKS}/recognise", {"through": "2099-01-01"})
    assert r.status_code == 422 and r.json()["code"] == "future_date"

    # Payout: the gateway pays 3400 into the bank and keeps 98 in fees.
    pay = {
        "payout_date": "2026-05-12",
        "amount": "3500",
        "fees": "98",
        "bank_account_id": acc["bank"],
        "reference": "pout_1",
    }
    r = staff.post(f"{BOOKS}/payouts", pay)
    assert r.status_code == 409 and r.json()["code"] == "payout_exceeds_clearing"
    clearing = b["accounts"]["gateway_clearing"]["id"]
    r = staff.post(f"{BOOKS}/payouts", pay | {"bank_account_id": clearing})
    assert r.status_code == 422
    r = staff.post(f"{BOOKS}/payouts", pay | {"amount": "3400"})
    assert r.status_code == 201, r.text
    assert _jlines(staff, r.json()["journal_entry_id"]) == {
        "1200": ("3400.00", "0.00"),
        "6000": ("98.00", "0.00"),
        "1250": ("0.00", "3498.00"),
    }
    rec = staff.get(f"{BOOKS}/reconciliation").json()
    assert rec["clearing_balance"] == "0.00" and rec["unrecognised"] == "0.00"
    assert [p["payment_id"] for p in rec["foreign_currency"]] == [usd]
    assert {p["posting"] for p in rec["recent"]} == {"posted", "not_posted"}
    assert rec["failed"] == [] and rec["refunds"] == []

    # The paying companies see nothing of this, and their own books are untouched.
    assert ka.get(BOOKS).status_code == 404
    assert ka.get(f"{AC}/invoices").json() == []


@pytest.mark.db
def test_failures_are_kept_and_retried(new_client: Callable[[], Client], clean_db: str) -> None:
    staff, _ = _platform(new_client, clean_db)
    ka = signup(new_client, "ka@example.com", "Sunrise")
    ka_org = ka.me()["active_organization_id"]
    # Before the platform's books start: refused, kept as failed.
    early = _pay(clean_db, ka_org, "1180.00", paid="2026-03-20T10:00:00+05:30")
    # In a locked period: refused until the lock moves.
    assert staff.patch(f"{AC}/settings", {"lock_date": "2026-05-31"}).status_code == 200
    _pay(clean_db, ka_org, "2360.00")
    assert staff.post(f"{BOOKS}/sync").json() == {"posted": 0, "failed": 2}
    assert staff.post(f"{BOOKS}/sync").json() == {"posted": 0, "failed": 2}
    rec = staff.get(f"{BOOKS}/reconciliation").json()
    failed = {p["payment_id"]: p for p in rec["failed"]}
    assert failed[early]["attempts"] == 2 and "books start" in failed[early]["error"]
    assert len(failed) == 2
    assert staff.get(BOOKS).json()["failed"] == 2

    assert staff.patch(f"{AC}/settings", {"lock_date": None}).status_code == 200
    assert staff.post(f"{BOOKS}/sync").json() == {"posted": 1, "failed": 1}
    b = staff.get(BOOKS).json()
    assert (b["posted"], b["failed"]) == (1, 1)
    # Changing the books company once payments are posted is refused.
    ka_books = _books(ka, **KA)
    del ka_books
    r = staff.put(BOOKS, {"organization_id": ka_org, "gst_rate": "18", "sac_code": SAC})
    assert r.status_code == 409 and r.json()["code"] == "platform_books_in_use"


@pytest.mark.db
def test_refunds_listed_and_bill_of_supply(new_client: Callable[[], Client], clean_db: str) -> None:
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    # Unregistered platform company: bills of supply, no GST carved out.
    _books(staff, gst_registration="unregistered", gstin=None, gst_state_code="27")
    org = staff.me()["active_organization_id"]
    r = staff.put(BOOKS, {"organization_id": org, "gst_rate": "18", "sac_code": SAC})
    assert r.status_code == 200, r.text
    ka = signup(new_client, "ka@example.com", "Sunrise")
    ka_org = ka.me()["active_organization_id"]
    refunded = _pay(clean_db, ka_org, "2499.00", status="refunded")
    _pay(clean_db, ka_org, "2499.00")
    assert staff.post(f"{BOOKS}/sync").json() == {"posted": 1, "failed": 0}
    inv = staff.get(f"{AC}/invoices").json()[0]
    inv = staff.get(f"{AC}/invoices/{inv['id']}").json()
    assert inv["kind"] == "bill_of_supply"
    assert (inv["subtotal"], inv["igst"], inv["cgst"], inv["total"]) == (
        "2499.00", "0.00", "0.00", "2499.00",
    )  # fmt: skip
    rec = staff.get(f"{BOOKS}/reconciliation").json()
    assert [p["payment_id"] for p in rec["refunds"]] == [refunded]


@pytest.mark.db
def test_only_platform_admins(new_client: Callable[[], Client], clean_db: str) -> None:
    staff, _ = _platform(new_client, clean_db)
    other = signup(new_client, "b@example.com", "Org B")
    _books(other, **KA)
    other_org = other.me()["active_organization_id"]
    for method, path, body in (
        ("get", BOOKS, None),
        ("put", BOOKS, {"organization_id": other_org, "gst_rate": "18", "sac_code": SAC}),
        ("post", f"{BOOKS}/sync", None),
        ("post", f"{BOOKS}/recognise", {"through": "2026-05-01"}),
        ("get", f"{BOOKS}/reconciliation", None),
    ):
        fn = getattr(other, method)
        r = fn(path, body) if body is not None else fn(path)
        assert r.status_code == 404, (path, r.text)
    # The configuration is unchanged.
    assert staff.get(BOOKS).json()["organization_id"] == staff.me()["active_organization_id"]
    # Bad input.
    r = staff.put(BOOKS, {"organization_id": other_org, "gst_rate": "18", "sac_code": "8541"})
    assert r.status_code == 422
    r = staff.put(BOOKS, {"organization_id": str(uuid.uuid4()), "gst_rate": "18", "sac_code": SAC})
    assert r.status_code == 422
    none = signup(new_client, "c@example.com", "Org C")
    r = staff.put(
        BOOKS,
        {"organization_id": none.me()["active_organization_id"], "gst_rate": "18", "sac_code": SAC},
    )
    assert r.status_code == 409 and r.json()["code"] == "books_not_set_up"


@pytest.mark.db
def test_checkout_webhook_posts_automatically(
    new_client: Callable[[], Client],
    clean_db: str,
    provider: TestProvider,  # noqa: F811
) -> None:
    staff, _ = _platform(new_client, clean_db)
    _plan(staff, "pro", "2499.00", max_members=10, max_active_projects=50)
    owner = signup(new_client, "owner@example.com", "Sunrise EPC")
    r = owner.post(f"{B}/subscribe", {"plan_code": "pro"})
    assert r.status_code == 200, r.text
    sub_id = r.json()["billing"]["open_checkout"]["id"]
    r = owner.post(f"{B}/test-checkout/{sub_id}", {"outcome": "paid"})
    assert r.status_code == 200, r.text
    b = staff.get(BOOKS).json()
    assert (b["posted"], b["failed"], b["pending"]) == (1, 0, 0)
    assert Decimal(b["clearing_balance"]) == Decimal("2499.00")
