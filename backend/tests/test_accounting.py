"""Accounting ledger core (Phase 9.1): setup, chart of accounts, balanced append-only journals,
lock date, reports, plan tiers, roles and tenant isolation."""

from collections.abc import Callable
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup
from tests.test_billing import PL, _make_admin, _plan

AC = "/api/v1/accounting"
SETUP = {
    "legal_name": "Sunrise EPC Private Limited",
    "gstin": "27AAPCS1234F1Z5",
    "pan": "AAPCS1234F",
    "books_start": "2026-04-01",
}


def _books(cl: Client, **extra: object) -> dict[str, str]:
    r = cl.post(f"{AC}/setup", SETUP | extra)
    assert r.status_code == 201, r.text
    return {a["system_key"] or a["code"]: a["id"] for a in cl.get(f"{AC}/accounts").json()}


def _jv(cl: Client, on: str, *lines: tuple[str, str, str], narration: str = "Test"):  # noqa: ANN202
    return cl.post(
        f"{AC}/journals",
        {
            "entry_date": on,
            "narration": narration,
            "lines": [{"account_id": a, "debit": d, "credit": c} for a, d, c in lines],
        },
    )


@pytest.mark.db
def test_setup_seeds_chart_and_checks_gst(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "a@example.com", "Org A")
    st = owner.get(f"{AC}/status").json()
    # No plans yet: billing is not set up, so nothing is limited.
    assert st["tier"] == "advanced" and st["set_up"] is False
    assert owner.get(f"{AC}/accounts").json()["code"] == "books_not_set_up"
    bad = owner.post(f"{AC}/setup", SETUP | {"gst_state_code": "29"})
    assert bad.status_code == 422 and bad.json()["code"] == "state_mismatch"
    bad = owner.post(f"{AC}/setup", {k: v for k, v in SETUP.items() if k != "gstin"})
    assert bad.status_code == 422 and bad.json()["code"] == "gstin_required"
    assert owner.post(f"{AC}/setup", SETUP | {"gstin": "27aapcs1234f1z5"}).status_code == 422
    acc = _books(owner)
    s = owner.get(f"{AC}/settings").json()
    assert s["gst_state_code"] == "27" and s["base_currency"] == "INR" and s["lock_date"] is None
    for key in ("cash", "bank", "receivables", "payables", "output_cgst", "input_igst", "sales"):
        assert key in acc
    assert owner.post(f"{AC}/setup", SETUP).json()["code"] == "books_already_set_up"
    assert owner.get(f"{AC}/status").json()["set_up"] is True
    # An unregistered business needs only its state.
    other = signup(new_client, "b@example.com", "Org B")
    r = other.post(
        f"{AC}/setup",
        {
            "legal_name": "B",
            "gst_registration": "unregistered",
            "gst_state_code": "24",
            "books_start": "2026-04-01",
        },
    )
    assert r.status_code == 201 and r.json()["gstin"] is None
    # System accounts can be renamed but stay active; codes are unique.
    r = owner.patch(f"{AC}/accounts/{acc['bank']}", {"name": "HDFC current account"})
    assert r.status_code == 200 and r.json()["name"] == "HDFC current account"
    assert owner.patch(f"{AC}/accounts/{acc['bank']}", {"is_active": False}).status_code == 409
    dup = {"code": "1200", "name": "x", "type": "asset", "group_name": "Bank", "kind": "bank"}
    assert owner.post(f"{AC}/accounts", dup).json()["code"] == "account_code_taken"


@pytest.mark.db
def test_journals_balance_number_report_and_reverse(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "a@example.com", "Org A")
    acc = _books(owner)
    cap, bank, cash, rent = acc["capital"], acc["bank"], acc["cash"], acc["5600"]
    r = _jv(owner, "2026-04-02", (bank, "500000", "0"), (cap, "0", "500000"), narration="Capital")
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["number"] == "JV/2026-27/00001" and first["total"] == "500000.00"
    assert [ln["account_code"] for ln in first["lines"]] == ["1200", "3100"]
    r = _jv(owner, "2026-05-10", (rent, "25000", "0"), (bank, "0", "20000"), (cash, "0", "5000"))
    assert r.status_code == 201 and r.json()["number"] == "JV/2026-27/00002"
    rent_jv = r.json()
    # A new financial year restarts numbering.
    r = _jv(owner, "2027-04-01", (cash, "1000", "0"), (bank, "0", "1000"))
    assert r.json()["number"] == "JV/2027-28/00001"

    bad = _jv(owner, "2026-05-11", (rent, "100", "0"), (bank, "0", "99"))
    assert bad.status_code == 422 and bad.json()["code"] == "not_balanced"
    bad = _jv(owner, "2026-05-11", (rent, "100", "100"), (bank, "0", "100"))
    assert bad.json()["code"] == "invalid_line"
    assert _jv(owner, "2026-03-31", (rent, "1", "0"), (bank, "0", "1")).json()["code"] == (
        "before_books_start"
    )
    single = owner.post(
        f"{AC}/journals",
        {"entry_date": "2026-05-11", "lines": [{"account_id": rent, "debit": "1"}]},
    )
    assert single.status_code == 422

    tb = owner.get(f"{AC}/reports/trial-balance?as_of=2027-03-31").json()
    assert tb["total_debit"] == tb["total_credit"] == "505000.00"
    by = {row["code"]: row for row in tb["rows"]}
    assert by["1200"]["debit"] == "480000.00" and by["1100"]["credit"] == "5000.00"

    led = owner.get(f"{AC}/accounts/{bank}/ledger?date_from=2026-05-01&date_to=2027-03-31").json()
    assert led["opening"] == "500000.00" and led["closing"] == "480000.00"
    assert [x["balance"] for x in led["rows"]] == ["480000.00"]

    r = owner.post(f"{AC}/journals/{rent_jv['id']}/reverse", {"entry_date": "2026-05-12"})
    assert r.status_code == 201, r.text
    rev = r.json()
    assert rev["reverses_id"] == rent_jv["id"] and rev["source_type"] == "reversal"
    assert [(x["debit"], x["credit"]) for x in rev["lines"]] == [
        ("0.00", "25000.00"),
        ("20000.00", "0.00"),
        ("5000.00", "0.00"),
    ]
    assert owner.get(f"{AC}/journals/{rent_jv['id']}").json()["reversed_by_id"] == rev["id"]
    again = owner.post(f"{AC}/journals/{rent_jv['id']}/reverse", {"entry_date": "2026-05-12"})
    assert again.json()["code"] == "already_reversed"
    assert (
        owner.post(f"{AC}/journals/{rev['id']}/reverse", {"entry_date": "2026-05-12"}).json()[
            "code"
        ]
        == "is_reversal"
    )
    tb = owner.get(f"{AC}/reports/trial-balance?as_of=2027-03-31").json()
    assert {r["code"] for r in tb["rows"]} == {"1200", "3100"}
    listed = owner.get(f"{AC}/journals?date_to=2027-03-31").json()
    assert [j["number"] for j in listed] == [
        "JV/2026-27/00003",
        "JV/2026-27/00002",
        "JV/2026-27/00001",
    ]


@pytest.mark.db
def test_lock_date_blocks_posting(new_client: Callable[[], Client], clean_db: str) -> None:
    owner = signup(new_client, "a@example.com", "Org A")
    acc = _books(owner)
    assert (
        _jv(owner, "2026-06-30", (acc["cash"], "10", "0"), (acc["bank"], "0", "10")).status_code
        == 201
    )
    assert owner.patch(f"{AC}/settings", {"lock_date": "2026-03-01"}).json()["code"] == (
        "lock_before_books"
    )
    r = owner.patch(f"{AC}/settings", {"lock_date": "2026-06-30"})
    assert r.status_code == 200 and r.json()["lock_date"] == "2026-06-30"
    r = _jv(owner, "2026-06-30", (acc["cash"], "10", "0"), (acc["bank"], "0", "10"))
    assert r.status_code == 409 and r.json()["code"] == "period_locked"
    assert (
        _jv(owner, "2026-07-01", (acc["cash"], "10", "0"), (acc["bank"], "0", "10")).status_code
        == 201
    )
    # The database refuses it too.
    with create_engine(clean_db).connect() as c:
        org = c.execute(text("SELECT organization_id FROM accounting_settings")).scalar_one()
        with pytest.raises(DBAPIError, match="locked"):
            c.execute(
                text(
                    "INSERT INTO journal_entries (organization_id, number, entry_date, "
                    "source_type, total) VALUES (:o, 'X/1', '2026-06-01', 'manual', 1)"
                ),
                {"o": org},
            )


@pytest.mark.db
def test_database_keeps_ledger_balanced_and_append_only(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    owner = signup(new_client, "a@example.com", "Org A")
    acc = _books(owner)
    jv = _jv(owner, "2026-04-10", (acc["cash"], "10", "0"), (acc["bank"], "0", "10")).json()
    eng = create_engine(clean_db)
    with eng.connect() as c:
        org = c.execute(text("SELECT organization_id FROM accounting_settings")).scalar_one()

    def run(sql: str, **p: object) -> None:
        with eng.begin() as c:
            for stmt in filter(str.strip, sql.split(";")):
                c.execute(text(stmt), {"o": org, **p})

    entry = (
        "INSERT INTO journal_entries (id, organization_id, number, entry_date, source_type, "
        "total) VALUES ('00000000-0000-0000-0000-0000000000e1', :o, 'X/1', '2026-04-11', "
        "'manual', 10);"
    )
    line = (
        "INSERT INTO journal_lines (entry_id, organization_id, line_no, account_id, debit, "
        "credit) VALUES ('00000000-0000-0000-0000-0000000000e1', :o, {n}, :{a}, {d}, {c});"
    )
    with pytest.raises(DBAPIError, match="does not balance"):
        run(
            entry + line.format(n=1, a="a", d=10, c=0) + line.format(n=2, a="b", d=0, c=9),
            a=acc["cash"],
            b=acc["bank"],
        )
    with pytest.raises(DBAPIError, match="does not balance"):
        run(entry)  # no lines
    with pytest.raises(DBAPIError, match="cannot change"):
        run("UPDATE journal_lines SET debit = 20 WHERE debit = 10")
    with pytest.raises(DBAPIError, match="cannot change"):
        run("UPDATE journal_entries SET narration = 'x'")
    with pytest.raises(DBAPIError, match="not deleted"):
        run("DELETE FROM journal_entries")
    with pytest.raises(DBAPIError, match="only be added"):
        run(
            "INSERT INTO journal_lines (entry_id, organization_id, line_no, account_id, debit) "
            "VALUES (:e, :o, 3, :a, 5); INSERT INTO journal_lines (entry_id, organization_id, "
            "line_no, account_id, credit) VALUES (:e, :o, 4, :b, 5)",
            e=jv["id"],
            a=acc["cash"],
            b=acc["bank"],
        )
    with pytest.raises(DBAPIError, match="fixed once"):
        run("UPDATE accounts SET type = 'expense' WHERE id = :a", a=acc["cash"])
    with pytest.raises(DBAPIError, match="not deleted"):
        run("DELETE FROM accounts WHERE code = '5600'")
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM journal_entries")).scalar_one() == 1


@pytest.mark.db
def test_plan_tiers_gate_features(new_client: Callable[[], Client], clean_db: str) -> None:
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    basic = _plan(staff, "starter", "0")
    assert basic["accounting_tier"] == "basic"
    assert staff.patch(f"{PL}/plans/{basic['id']}", {"is_default": True}).status_code == 200
    owner = signup(new_client, "owner@example.com", "Sunrise EPC")
    st = owner.get(f"{AC}/status").json()
    assert st["tier"] == "basic"
    assert st["features"]["journals.manual"] is False and st["features"]["setup"] is True
    acc = _books(owner)
    # Basic: bank and cash accounts, reading the ledger.
    r = owner.post(
        f"{AC}/accounts",
        {"code": "1201", "name": "SBI", "type": "asset", "group_name": "Bank", "kind": "bank"},
    )
    assert r.status_code == 201
    assert owner.get(f"{AC}/journals").status_code == 200
    # Advanced only.
    for resp in (
        _jv(owner, "2026-04-10", (acc["cash"], "10", "0"), (acc["bank"], "0", "10")),
        owner.get(f"{AC}/reports/trial-balance"),
        owner.get(f"{AC}/accounts/{acc['bank']}/ledger"),
        owner.patch(f"{AC}/settings", {"lock_date": "2026-04-30"}),
        owner.post(
            f"{AC}/accounts",
            {"code": "5999", "name": "Misc", "type": "expense", "group_name": "Other expenses"},
        ),
    ):
        assert resp.status_code == 402, resp.text
        body = resp.json()
        assert body["code"] == "plan_upgrade_required"
        assert body["details"]["required_tier"] == "advanced"
    # Basic can still change its own GST details.
    assert owner.patch(f"{AC}/settings", {"pan": "AAPCS9999F"}).status_code == 200
    # The owner moves the plan to advanced: allowed on an active plan.
    r = staff.patch(f"{PL}/plans/{basic['id']}", {"accounting_tier": "advanced"})
    assert r.status_code == 200 and r.json()["accounting_tier"] == "advanced"
    assert (
        _jv(owner, "2026-04-10", (acc["cash"], "10", "0"), (acc["bank"], "0", "10")).status_code
        == 201
    )
    # A plan without accounting: everything but status is refused; posted data stays.
    assert staff.patch(f"{PL}/plans/{basic['id']}", {"accounting_tier": "none"}).status_code == 200
    assert owner.get(f"{AC}/status").json()["tier"] == "none"
    assert owner.get(f"{AC}/journals").status_code == 402
    other = signup(new_client, "c@example.com", "Org C")
    assert other.post(f"{AC}/setup", SETUP).json()["details"]["required_tier"] == "basic"
    assert staff.patch(f"{PL}/plans/{basic['id']}", {"accounting_tier": "gold"}).status_code == 422


@pytest.mark.db
def test_roles_and_tenant_isolation(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    acc = _books(a)
    jv = _jv(a, "2026-04-10", (acc["cash"], "10", "0"), (acc["bank"], "0", "10")).json()
    eng_tok = invite(a, "e@example.com", "engineer")
    engineer = join(new_client, eng_tok)
    assert engineer.get(f"{AC}/status").status_code == 200
    for resp in (
        engineer.get(f"{AC}/journals"),
        engineer.get(f"{AC}/accounts"),
        engineer.post(f"{AC}/setup", SETUP),
        _jv(engineer, "2026-04-10", (acc["cash"], "10", "0"), (acc["bank"], "0", "10")),
    ):
        assert resp.status_code == 403
    adm_tok = invite(a, "ad@example.com", "admin")
    admin = join(new_client, adm_tok)
    assert admin.get(f"{AC}/journals/{jv['id']}").status_code == 200

    b = signup(new_client, "b@example.com", "Org B")
    b_acc = _books(b)
    assert b.get(f"{AC}/journals/{jv['id']}").status_code == 404
    assert b.get(f"{AC}/journals").json() == []
    assert b.patch(f"{AC}/accounts/{acc['bank']}", {"name": "mine"}).status_code == 404
    assert b.get(f"{AC}/accounts/{acc['bank']}/ledger").status_code == 404
    assert (
        b.post(f"{AC}/journals/{jv['id']}/reverse", {"entry_date": "2026-04-11"}).status_code == 404
    )
    # B cannot post to A's accounts, even mixed with its own.
    r = _jv(b, "2026-04-10", (acc["cash"], "10", "0"), (b_acc["bank"], "0", "10"))
    assert r.status_code == 422 and r.json()["code"] == "account_not_found"
    tb = b.get(f"{AC}/reports/trial-balance?as_of=2026-12-31").json()
    assert tb["rows"] == [] and tb["total_debit"] == "0.00"
    assert (
        Decimal(a.get(f"{AC}/reports/trial-balance?as_of=2026-12-31").json()["total_debit"]) == 10
    )
