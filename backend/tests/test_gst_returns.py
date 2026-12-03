"""GST returns (Phase 9.4): GSTR-1 tables and JSON, GSTR-3B with credit set-off, filing record
and period lock, GSTR-1A, QRMP periods and due dates, CMP-08; tiers, roles and isolation."""

from collections.abc import Callable

import pytest

from tests.clients import Client, invite, join, signup
from tests.test_accounting import AC, _books
from tests.test_accounting_documents import INV, _customer, _draft, _issue, _line, _supplier
from tests.test_billing import PL, _make_admin, _plan
from tests.test_design import store  # noqa: F401 - in-memory file store fixture

pytestmark = pytest.mark.usefixtures("store")

GST = f"{AC}/gst"


def _cn(cl: Client, inv: str, value: str, on: str = "2026-05-20"):  # noqa: ANN202
    return cl.post(
        f"{AC}/notes",
        {
            "kind": "credit",
            "document_id": inv,
            "note_date": on,
            "reason": "discount",
            "lines": [{"description": "Discount", "taxable_value": value, "gst_rate": "18",
                       "hsn_sac": "8541"}],
        },
    )  # fmt: skip


def _month(cl: Client, *, notes: bool = True) -> dict:
    """A May 2026 of sales and purchases covering every GSTR-1 table."""
    acc = _books(cl)
    assert cl.get(f"{GST}/gstr1/052026").json()["code"] == "gst_filing_missing"
    assert cl.patch(f"{AC}/settings", {"gst_filing": "monthly"}).status_code == 200
    reg_local = _customer(cl, "Sharma Industries", gstin="27ABCDE1234F1Z5")
    reg_inter = _customer(cl, "Bengaluru Mills", gstin="29ABCDE1234F1Z5")
    walk_in = _customer(cl, "Mr Joshi")
    a = _issue(cl, _draft(cl, reg_local["id"], _line("Solar plant", "1", "100000", "18")))
    b = _issue(
        cl,
        _draft(cl, reg_inter["id"], _line("Modules", "10", "5000", "5"),
               _line("Spares", "1", "1000", "0")),
    )  # fmt: skip
    c = _issue(
        cl, _draft(cl, walk_in["id"], _line("Plant", "1", "200000", "12"), place_of_supply="29")
    )
    _issue(cl, _draft(cl, walk_in["id"], _line("Inverter", "1", "10000", "18"),
                      place_of_supply="24"))  # fmt: skip
    e = _issue(cl, _draft(cl, walk_in["id"], _line("Panels", "2", "10000", "18")))
    g = _issue(cl, _draft(cl, reg_local["id"], _line("Cable", "1", "1000", "18")))
    assert cl.post(f"{INV}/{g['id']}/cancel", {"reason": "duplicate"}).status_code == 200
    _draft(cl, reg_local["id"], _line("Not issued", "1", "999", "18"))
    if notes:
        assert _cn(cl, a["id"], "10000").status_code == 201
        assert _cn(cl, e["id"], "2000").status_code == 201
    sup = _supplier(cl, "Pune Solar Traders", gstin="27AAACP1234F1Z5")
    bill = cl.post(
        f"{AC}/bills",
        {
            "supplier_id": sup["id"],
            "supplier_invoice_number": "PST/1",
            "bill_date": "2026-05-05",
            "lines": [
                {"description": "Panels", "quantity": "1", "unit_price": "40000",
                 "gst_rate": "18", "hsn_sac": "8541"},
                {"description": "Fresh water", "quantity": "1", "unit_price": "500",
                 "gst_rate": "0"},
            ],
        },
    ).json()  # fmt: skip
    if not notes:
        return {"acc": acc, "a": a, "b": b, "c": c, "e": e, "reg_local": reg_local}
    dn = cl.post(
        f"{AC}/notes",
        {
            "kind": "debit", "document_id": bill["id"], "note_date": "2026-05-25",
            "reason": "return",
            "lines": [{"description": "Return", "taxable_value": "5000", "gst_rate": "18"}],
        },
    )  # fmt: skip
    assert dn.status_code == 201, dn.text
    return {"acc": acc, "a": a, "b": b, "c": c, "e": e, "reg_local": reg_local}


@pytest.mark.db
def test_gstr1_and_gstr3b_from_the_books(new_client: Callable[[], Client]) -> None:
    cl = signup(new_client, "a@example.com", "Org A")
    m = _month(cl)
    r = cl.get(f"{GST}/gstr1/052026")
    assert r.status_code == 200, r.text
    g1 = r.json()
    assert (g1["start"], g1["end"], g1["filed"]) == ("2026-05-01", "2026-05-31", None)
    j = g1["payload"]
    assert j["gstin"] == "27AAPCS1234F1Z5" and j["fp"] == "052026"
    assert [x["ctin"] for x in j["b2b"]] == ["27ABCDE1234F1Z5", "29ABCDE1234F1Z5"]
    a_inv = j["b2b"][0]["inv"][0]
    assert (a_inv["inum"], a_inv["idt"], a_inv["val"], a_inv["pos"]) == (
        m["a"]["number"], "10-05-2026", 118000.0, "27",
    )  # fmt: skip
    assert a_inv["itms"][0]["itm_det"] == {
        "txval": 100000.0, "rt": 18.0, "iamt": 0.0, "camt": 9000.0, "samt": 9000.0,
        "csamt": 0.0,
    }  # fmt: skip
    b_inv = j["b2b"][1]["inv"][0]
    assert b_inv["val"] == 53500.0 and len(b_inv["itms"]) == 1  # the 0% line goes to nil
    assert b_inv["itms"][0]["itm_det"]["iamt"] == 2500.0
    assert j["b2cl"] == [{"pos": "29", "inv": [{
        "inum": m["c"]["number"], "idt": "10-05-2026", "val": 224000.0,
        "itms": [{"num": 1, "itm_det": {"txval": 200000.0, "rt": 12.0, "iamt": 24000.0,
                                        "camt": 0.0, "samt": 0.0, "csamt": 0.0}}],
    }]}]  # fmt: skip
    assert [(x["sply_ty"], x["pos"], x["txval"], x["iamt"], x["camt"]) for x in j["b2cs"]] == [
        ("INTER", "24", 10000.0, 1800.0, 0.0),
        ("INTRA", "27", 18000.0, 0.0, 1620.0),
    ]
    assert j["cdnr"][0]["ctin"] == "27ABCDE1234F1Z5"
    nt = j["cdnr"][0]["nt"][0]
    assert (nt["nt_num"], nt["ntty"], nt["val"]) == ("CN/2026-27/00001", "C", 11800.0)
    assert j["nil"]["inv"] == [
        {"sply_ty": "INTRB2B", "nil_amt": 1000.0, "expt_amt": 0.0, "ngsup_amt": 0.0}
    ]
    hb = {(h["hsn_sc"], h["rt"]): h for h in j["hsn"]["hsn_b2b"]}
    assert hb[("8541", 18.0)]["txval"] == 90000.0 and hb[("8541", 18.0)]["uqc"] == "NOS"
    docs = j["doc_issue"]["doc_det"]
    inv_docs = docs[0]["docs"][0]
    assert (inv_docs["totnum"], inv_docs["cancel"], inv_docs["net_issue"]) == (6, 1, 5)
    assert docs[1]["doc_num"] == 5 and docs[1]["docs"][0]["totnum"] == 2
    assert g1["summary"]["b2b"]["count"] == 2 and g1["summary"]["b2cs"]["count"] == 2
    f = cl.get(f"{GST}/gstr1/052026?format=json")
    assert f.status_code == 200 and "attachment" in f.headers["content-disposition"]
    assert f.json()["fp"] == "052026"

    g3 = cl.get(f"{GST}/gstr3b/052026").json()
    sup = g3["payload"]["sup_details"]
    assert sup["osup_det"] == {
        "txval": 368000.0, "iamt": 28300.0, "camt": 9720.0, "samt": 9720.0, "csamt": 0.0,
    }  # fmt: skip
    assert sup["osup_nil_exmp"] == {"txval": 1000.0}
    assert g3["payload"]["inter_sup"]["unreg_details"] == [
        {"pos": "24", "txval": 10000.0, "iamt": 1800.0},
        {"pos": "29", "txval": 200000.0, "iamt": 24000.0},
    ]
    itc = g3["payload"]["itc_elg"]
    assert itc["itc_avl"][-1] == {"ty": "OTH", "iamt": 0.0, "camt": 3600.0, "samt": 3600.0,
                                  "csamt": 0.0}  # fmt: skip
    assert itc["itc_rev"][-1]["camt"] == 450.0
    assert itc["itc_net"]["camt"] == 3150.0
    assert g3["payload"]["inward_sup"]["isup_details"][0] == {
        "ty": "GST", "inter": 0.0, "intra": 500.0,
    }  # fmt: skip
    pay = g3["summary"]
    assert pay["paid_by_credit"] == {"iamt": 0.0, "camt": 3150.0, "samt": 3150.0}
    assert pay["cash"] == {"iamt": 28300.0, "camt": 6570.0, "samt": 6570.0}
    assert cl.get(f"{GST}/gstr1/132026").json()["code"] == "invalid_period"
    assert cl.get(f"{GST}/cmp08/062026").json()["code"] == "not_composition"


@pytest.mark.db
def test_filing_locks_period_and_gstr1a(new_client: Callable[[], Client]) -> None:
    cl = signup(new_client, "a@example.com", "Org A")
    m = _month(cl)
    filed = {"filed_on": "2026-06-10", "arn": "AA2706261234567"}
    early = cl.post(f"{GST}/returns/GSTR1/052026/filed", filed | {"filed_on": "2026-05-30"})
    assert early.json()["code"] == "filed_before_period_end"
    r = cl.post(f"{GST}/returns/GSTR1/052026/filed", filed)
    assert r.status_code == 201, r.text
    assert cl.post(f"{GST}/returns/GSTR1/052026/filed", filed).json()["code"] == "return_filed"
    assert cl.get(f"{GST}/gstr1/052026").json()["filed"]["arn"] == "AA2706261234567"

    late = _draft(cl, m["reg_local"]["id"], _line("Late", "1", "500", "18"))
    assert cl.post(f"{INV}/{late['id']}/issue").json()["code"] == "gst_period_filed"
    assert cl.post(f"{INV}/{m['b']['id']}/cancel", {"reason": "oops"}).json()["code"] == (
        "gst_period_filed"
    )
    assert _cn(cl, m["a"]["id"], "100").json()["code"] == "gst_period_filed"
    assert _cn(cl, m["a"]["id"], "100", on="2026-06-01").status_code == 201

    # GSTR-1A: reopen, correct, file; only before GSTR-3B and once.
    assert cl.get(f"{GST}/gstr1a/052026").json()["summary"]["changed"] == {}
    r = cl.post(f"{GST}/returns/GSTR1/052026/amend")
    assert r.status_code == 200 and r.json()["status"] == "amending"
    assert cl.post(f"{GST}/returns/GSTR1/052026/amend").json()["code"] == "already_amending"
    added = _issue(cl, late)
    g1a = cl.get(f"{GST}/gstr1a/052026").json()
    assert g1a["summary"]["changed"] == {"b2b": 1}
    assert g1a["payload"]["b2b"][0]["inv"][0]["inum"] == added["number"]
    r = cl.post(f"{GST}/returns/GSTR1A/052026/filed", {"filed_on": "2026-06-15"})
    assert r.status_code == 201, r.text
    assert cl.get(f"{GST}/gstr1a/052026").json()["summary"]["changed"] == {}
    late2 = _draft(cl, m["reg_local"]["id"], _line("Later", "1", "500", "18"))
    assert cl.post(f"{INV}/{late2['id']}/issue").json()["code"] == "gst_period_filed"
    assert cl.post(f"{GST}/returns/GSTR1/052026/amend").json()["code"] == "gstr1a_filed"
    assert (
        cl.post(f"{GST}/returns/GSTR3B/052026/filed", {"filed_on": "2026-06-20"}).status_code == 201
    )  # noqa: E501

    # June: GSTR-3B filed first blocks a later GSTR-1A.
    assert (
        cl.post(f"{GST}/returns/GSTR1/062026/filed", {"filed_on": "2026-07-10"}).status_code == 201
    )  # noqa: E501
    assert (
        cl.post(f"{GST}/returns/GSTR3B/062026/filed", {"filed_on": "2026-07-20"}).status_code == 201
    )  # noqa: E501
    assert cl.post(f"{GST}/returns/GSTR1/062026/amend").json()["code"] == "gstr3b_filed"

    cal = cl.get(f"{GST}/calendar?fy=2026-27").json()
    assert cal["gst_filing"] == "monthly" and len(cal["periods"]) == 12
    may = next(p for p in cal["periods"] if p["period"] == "052026")
    assert may["returns"] == {"GSTR1": "2026-06-11", "GSTR3B": "2026-06-20"}
    assert set(may["filed"]) == {"GSTR1", "GSTR1A", "GSTR3B"}

    # Quarterly (QRMP): periods are quarters, named by their last month.
    assert cl.patch(f"{AC}/settings", {"gst_filing": "quarterly"}).status_code == 200
    assert cl.get(f"{GST}/gstr1/052026").json()["code"] == "invalid_period"
    q = cl.get(f"{GST}/gstr3b/092026").json()
    assert (q["start"], q["end"]) == ("2026-07-01", "2026-09-30")
    cal = cl.get(f"{GST}/calendar?fy=2026-27").json()
    assert len(cal["periods"]) == 4
    assert cal["periods"][1]["returns"] == {"GSTR1": "2026-10-13", "GSTR3B": "2026-10-22"}


@pytest.mark.db
def test_composition_cmp08(new_client: Callable[[], Client]) -> None:
    cl = signup(new_client, "a@example.com", "Org A")
    _books(cl, gst_registration="composition")
    cust = _customer(cl, "Mr Joshi")
    inv = _issue(cl, _draft(cl, cust["id"], _line("Plant", "1", "100000", "0")))
    assert inv["kind"] == "bill_of_supply"
    assert cl.get(f"{GST}/gstr1/062026").json()["code"] == "not_regular_gst"
    assert cl.get(f"{GST}/cmp08/062026").json()["code"] == "composition_rate_missing"
    assert cl.patch(f"{AC}/settings", {"composition_rate": "1.00"}).status_code == 200
    c = cl.get(f"{GST}/cmp08/062026").json()
    assert c["payload"]["outward"] == {"txval": 100000.0, "camt": 500.0, "samt": 500.0,
                                       "iamt": 0.0}  # fmt: skip
    assert c["summary"]["tax_payable"] == 1000.0
    assert cl.get(f"{GST}/cmp08/052026").json()["code"] == "invalid_period"
    cal = cl.get(f"{GST}/calendar?fy=2026-27").json()
    assert cal["periods"][0]["returns"] == {"CMP08": "2026-07-18"}
    r = cl.post(f"{GST}/returns/CMP08/062026/filed", {"filed_on": "2026-07-15"})
    assert r.status_code == 201, r.text
    d = _draft(cl, cust["id"], _line("More", "1", "100", "0"))
    assert cl.post(f"{INV}/{d['id']}/issue").json()["code"] == "gst_period_filed"


@pytest.mark.db
def test_gst_tiers_roles_and_isolation(new_client: Callable[[], Client], clean_db: str) -> None:
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    plan = _plan(staff, "starter", "0")
    assert staff.patch(f"{PL}/plans/{plan['id']}", {"is_default": True}).status_code == 200
    a = signup(new_client, "a@example.com", "Org A")
    _month(a, notes=False)
    assert a.get(f"{GST}/gstr1/052026").status_code == 200  # Basic prepares returns
    assert (
        a.post(f"{GST}/returns/GSTR1/052026/filed", {"filed_on": "2026-06-10"}).status_code == 201
    )  # noqa: E501
    for resp in (a.get(f"{GST}/gstr1a/052026"), a.post(f"{GST}/returns/GSTR1/052026/amend")):
        assert resp.status_code == 402
        assert resp.json()["details"]["required_tier"] == "advanced"

    sales = join(new_client, invite(a, "s@example.com", "sales"))
    assert sales.get(f"{GST}/gstr1/052026").status_code == 403
    assert (
        sales.post(f"{GST}/returns/GSTR3B/052026/filed", {"filed_on": "2026-06-20"}).status_code
        == 403
    )  # noqa: E501

    b = signup(new_client, "b@example.com", "Org B")
    _books(b, gstin="27AAPCB1234F1Z5", pan="AAPCB1234F")
    assert b.patch(f"{AC}/settings", {"gst_filing": "monthly"}).status_code == 200
    gb = b.get(f"{GST}/gstr1/052026").json()
    assert gb["filed"] is None and "b2b" not in gb["payload"]
    assert (
        b.get(f"{GST}/gstr3b/052026").json()["payload"]["sup_details"]["osup_det"]["txval"] == 0.0
    )  # noqa: E501
    assert all(not p["filed"] for p in b.get(f"{GST}/calendar").json()["periods"])
