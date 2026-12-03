"""Bank statement import and reconciliation (Phase 9.6b)."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest

from app.accounting import bankcsv
from tests.clients import Client, invite, join, signup
from tests.test_accounting import AC, _books, _jv
from tests.test_billing import PL, _make_admin, _plan

BANK = f"{AC}/bank"
D = Decimal

HDFC = """Account statement for 50100012345678
From 01/05/26 to 31/05/26

Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
02/05/26,NEFT CR-CAPITAL FROM OWNER,N123456,02/05/26,,"50,000.00","50,000.00"
06/05/26,CHQ PAID-RENT MAY,000111,06/05/26,"25,000.00",,"25,000.00"
31/05/26,SERVICE CHARGES,,31/05/26,118.00,,"24,882.00"
31/05/26,CREDIT INTEREST,,31/05/26,,45.00,"24,927.00"
,,,,,,
Total,,,,"25,118.00","50,045.00",
"""


def test_parse_statement_layouts() -> None:
    p = bankcsv.parse(HDFC)
    assert [(r.txn_date, r.amount, r.reference) for r in p.rows] == [
        (date(2026, 5, 2), D("50000.00"), "N123456"),
        (date(2026, 5, 6), D("-25000.00"), "000111"),
        (date(2026, 5, 31), D("-118.00"), None),
        (date(2026, 5, 31), D("45.00"), None),
    ]
    assert p.rows[3].balance == D("24927.00")
    assert p.errors == [(10, "Not a transaction: no date")]
    # One signed amount with a Dr/Cr column, dates like 05-Jun-2026.
    signed = "Txn Date,Description,Amount,Dr/Cr,Balance\n05-Jun-2026,UPI/AMAZON,499.00,DR,1000\n"
    signed += "06-Jun-2026,UPI/REFUND,(10.00),,990\n07-Jun-2026,SALARY,₹ 1,CR,991\n"
    p = bankcsv.parse(signed)
    assert [r.amount for r in p.rows] == [D("-499.00"), D("-10.00"), D("1.00")]
    # The same transaction twice in one file is two transactions.
    twice = "Date,Description,Debit,Credit\n01/06/2026,ATM,500,\n01/06/2026,ATM,500,\n"
    p = bankcsv.parse(twice)
    assert len({r.fingerprint for r in p.rows}) == 2
    assert bankcsv.parse("a,b,c\n1,2,3\n").errors[0][0] == 0


def _setup(cl: Client) -> dict[str, str]:
    acc = _books(cl)
    for on, dr, cr, amt, what in (
        ("2026-05-02", acc["bank"], acc["capital"], "50000", "Capital from the owner"),
        ("2026-05-05", acc["5600"], acc["bank"], "25000", "Rent May cheque 000111"),
        ("2026-05-28", acc["5900"], acc["bank"], "10000", "Office supplies cheque 000112"),
    ):
        r = _jv(cl, on, (dr, amt, "0"), (cr, "0", amt), narration=what)
        assert r.status_code == 201, r.text
    return acc


@pytest.mark.db
def test_import_match_post_and_reconcile(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _setup(a)
    bank = acc["bank"]
    r = a.post(f"{BANK}/{bank}/import", {"csv": HDFC, "filename": "may.csv"})
    assert r.status_code == 201, r.text
    assert r.json() | {"errors": None} == {"added": 4, "skipped": 0, "matched": 2, "errors": None}
    again = a.post(f"{BANK}/{bank}/import", {"csv": HDFC}).json()
    assert (again["added"], again["skipped"], again["matched"]) == (0, 4, 0)
    assert a.post(f"{BANK}/{bank}/import", {"csv": "nothing here"}).status_code == 422

    rec = a.get(f"{BANK}/{bank}?as_of=2026-05-31").json()
    assert rec["book_balance"] == "15000.00"
    assert rec["payments_not_on_statement"] == "10000.00"
    assert rec["deposits_not_on_statement"] == "0.00"
    assert rec["statement_not_in_books"] == "-73.00"
    assert rec["expected_statement_balance"] == "24927.00"
    assert rec["statement_balance"] == "24927.00" and rec["difference"] == "0.00"
    open_lines = {s["description"]: s for s in rec["statement_lines"]}
    assert set(open_lines) == {"SERVICE CHARGES", "CREDIT INTEREST"}
    assert [b["amount"] for b in rec["book_lines"]] == ["-10000.00"]

    # Book the charges and interest straight from the statement.
    r = a.post(
        f"{BANK}/lines/{open_lines['SERVICE CHARGES']['id']}/post",
        {"account_id": acc["bank_charges"]},
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "matched" and r.json()["journal_number"].startswith("JV/")
    r = a.post(
        f"{BANK}/lines/{open_lines['CREDIT INTEREST']['id']}/post", {"account_id": acc["4300"]}
    )
    assert r.status_code == 201
    r = a.post(
        f"{BANK}/lines/{open_lines['CREDIT INTEREST']['id']}/post", {"account_id": acc["4300"]}
    )
    assert r.json()["code"] == "line_not_open"
    rec = a.get(f"{BANK}/{bank}?as_of=2026-05-31").json()
    assert rec["book_balance"] == "14927.00" and rec["difference"] == "0.00"
    assert rec["statement_lines"] == []

    # Unmatch, then match by hand; amounts must agree.
    all_lines = a.get(f"{BANK}/{bank}?as_of=2026-05-31&show=all").json()["statement_lines"]
    rent = next(s for s in all_lines if s["description"].startswith("CHQ PAID"))
    assert rent["status"] == "matched"
    assert a.post(f"{BANK}/lines/{rent['id']}/unmatch").json()["status"] == "unmatched"
    rec = a.get(f"{BANK}/{bank}?as_of=2026-05-31").json()
    rent_book = next(b for b in rec["book_lines"] if b["amount"] == "-25000.00")
    other = next(b for b in rec["book_lines"] if b["amount"] == "-10000.00")
    r = a.post(f"{BANK}/lines/{rent['id']}/match", {"journal_line_id": other["journal_line_id"]})
    assert r.status_code == 422 and r.json()["code"] == "amount_mismatch"
    r = a.post(
        f"{BANK}/lines/{rent['id']}/match", {"journal_line_id": rent_book["journal_line_id"]}
    )
    assert r.status_code == 200 and r.json()["status"] == "matched"
    # Ignore and restore.
    assert a.post(f"{BANK}/lines/{rent['id']}/ignore").json()["code"] == "line_not_open"
    assert a.post(f"{BANK}/lines/{rent['id']}/unmatch").status_code == 200
    assert a.post(f"{BANK}/lines/{rent['id']}/ignore").json()["status"] == "ignored"
    assert a.post(f"{BANK}/{bank}/auto-match").json() == {"matched": 0}
    assert a.post(f"{BANK}/lines/{rent['id']}/unmatch").status_code == 200
    assert a.post(f"{BANK}/{bank}/auto-match").json() == {"matched": 1}

    accts = a.get(f"{BANK}/accounts").json()
    assert accts[0]["statement_lines"] == 4 and accts[0]["unmatched"] == 0
    assert accts[0]["last_statement_date"] == "2026-05-31"
    # Only bank accounts.
    assert a.post(f"{BANK}/{acc['cash']}/import", {"csv": HDFC}).status_code == 422


@pytest.mark.db
def test_bank_isolation_roles_and_tier(new_client: Callable[[], Client], clean_db: str) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _setup(a)
    a.post(f"{BANK}/{acc['bank']}/import", {"csv": HDFC})
    line = a.get(f"{BANK}/{acc['bank']}").json()["statement_lines"][0]
    b = signup(new_client, "b@example.com", "Org B")
    b_acc = _books(b, gstin="27AABCB1234K1Z5", pan="AABCB1234K")
    assert b.post(f"{BANK}/{acc['bank']}/import", {"csv": HDFC}).status_code == 422
    assert b.get(f"{BANK}/{acc['bank']}").status_code == 422
    assert b.post(f"{BANK}/lines/{line['id']}/ignore").status_code == 404
    r = b.post(f"{BANK}/lines/{line['id']}/post", {"account_id": b_acc["bank_charges"]})
    assert r.status_code == 404
    assert b.get(f"{BANK}/accounts").json()[0]["statement_lines"] == 0
    # b cannot match its own line to a's journal line.
    b.post(f"{BANK}/{b_acc['bank']}/import", {"csv": HDFC})
    b_line = b.get(f"{BANK}/{b_acc['bank']}").json()["statement_lines"][0]
    a_book = a.get(f"{BANK}/{acc['bank']}").json()["book_lines"][0]
    r = b.post(f"{BANK}/lines/{b_line['id']}/match", {"journal_line_id": a_book["journal_line_id"]})
    assert r.status_code == 422

    sales = join(new_client, invite(a, "s@example.com", "sales"))
    assert sales.get(f"{BANK}/accounts").status_code == 403

    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    plan = _plan(staff, "starter", "0")
    assert staff.patch(f"{PL}/plans/{plan['id']}", {"is_default": True}).status_code == 200
    assert a.get(f"{BANK}/accounts").status_code == 402
    assert a.post(f"{BANK}/{acc['bank']}/import", {"csv": HDFC}).status_code == 402
