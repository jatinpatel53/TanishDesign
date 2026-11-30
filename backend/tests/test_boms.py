"""Bills of materials: built from the design and string check, priced from offers with alternatives,
tax and exchange rates never assumed, release freezes everything, and later catalogue or price
changes do not alter a released BOM."""

from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup
from tests.test_design import _project
from tests.test_engineering import INVERTER_SPEC, _body, _product, _setup

P = "/api/v1/projects"
S = "/api/v1/sourcing"
C = "/api/v1/catalogue"


def _offer(cl: Client, sid: str, pid: str, price: str, **extra: Any) -> dict:
    r = cl.post(
        f"{S}/offers",
        {
            "supplier_id": sid,
            "product_id": pid,
            "region_code": "IN-MH",
            "currency_code": "INR",
            "unit_price": price,
            "source": "Price list Nov 2026",
            **extra,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _ready(new_client: Callable[[], Client]) -> dict:
    """Design with 16 modules, a passing string check and offers for module and inverter."""
    s = _setup(new_client)
    a, p = s["owner"], s["project"]
    run = a.post(f"{P}/{p['id']}/revisions/1/string-checks", _body(s["inv"])).json()
    assert run["status"] == "pass"
    sup = a.post(f"{S}/suppliers", {"name": "Sun Traders"}).json()["id"]
    sup2 = a.post(f"{S}/suppliers", {"name": "Volt Distributors"}).json()["id"]
    s["mod_offer"] = _offer(a, sup, s["mod"][0], "11500")
    s["mod_offer2"] = _offer(a, sup2, s["mod"][0], "11200")
    s["inv_offer"] = _offer(a, sup, s["inv"][0], "59000", tax_included=True)
    s["sup"] = sup
    return s


def _create(a: Client, p: dict, **body: Any) -> dict:
    r = a.post(f"{P}/{p['id']}/revisions/1/boms", {"currency_code": "INR", **body})
    assert r.status_code == 201, r.text
    return r.json()


def _patch_line(a: Client, p: dict, bom: dict, line: dict, **body: Any) -> dict:
    r = a.c.patch(
        f"{P}/{p['id']}/boms/{bom['id']}/lines/{line['id']}",
        json={"lock_version": bom["lock_version"], **body},
        headers=a._h(),
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.db
def test_generate_price_and_release(new_client: Callable[[], Client], clean_db: str) -> None:
    s = _ready(new_client)
    a, p = s["owner"], s["project"]
    bom = _create(a, p)
    assert bom["status"] == "draft" and bom["bom_number"] == 1
    mod, inv = bom["lines"]
    assert mod["category_code"] == "pv_module" and Decimal(mod["quantity"]) == 16
    assert mod["provenance"] == {"source": "roof_layout", "revision": 1, "module_count": 16}
    assert mod["spec_version_id"] == s["mod"][1] and "datasheet v1" in mod["description"]
    assert inv["category_code"] == "string_inverter" and Decimal(inv["quantity"]) == 1
    assert inv["provenance"]["source"] == "string_check"
    # Before a tax rate is entered the line has no price, but the chosen quote is shown.
    assert mod["price"] is None and Decimal(mod["quoted"]["unit_price"]) == 11200
    assert inv["quoted"]["tax_included"] is True
    # The cheapest current offer is chosen to start with; the alternatives are listed.
    assert mod["supplier_offer_id"] == s["mod_offer2"]["id"]
    opts = a.get(f"{P}/{p['id']}/boms/{bom['id']}/lines/{mod['id']}/offers").json()
    assert [o["supplier_name"] for o in opts] == ["Volt Distributors", "Sun Traders"]
    assert all(o["created_at"] and o["valid_from"] for o in opts)
    # No tax rate is assumed, so nothing is priced and release is blocked.
    assert mod["price"] is None
    codes = {i["code"] for i in bom["issues"]}
    assert codes == {"tax_rate_missing"}
    r = a.post(f"{P}/{p['id']}/boms/{bom['id']}/release", {"lock_version": bom["lock_version"]})
    assert r.status_code == 422 and r.json()["code"] == "bom_has_issues"
    # Pick the other module offer, set tax on all lines.
    bom = _patch_line(a, p, bom, mod, supplier_offer_id=s["mod_offer"]["id"])
    r = a.post(
        f"{P}/{p['id']}/boms/{bom['id']}/tax",
        {"lock_version": bom["lock_version"], "tax_rate_percent": "12"},
    )
    bom = r.json()
    assert bom["issues"] == []
    mod, inv = bom["lines"]
    # 16 × 11500 = 184000 net, 12 % tax.
    assert Decimal(mod["price"]["net"]) == Decimal("184000.00")
    assert Decimal(mod["price"]["tax"]) == Decimal("22080.00")
    # Inverter offer includes tax: 59000 / 1.12 = 52678.57 net.
    assert Decimal(inv["price"]["unit_net"]) == Decimal("52678.57")
    assert Decimal(inv["price"]["gross"]) == Decimal("59000.00")
    assert Decimal(bom["totals"]["gross"]) == Decimal("265080.00")
    # Stale lock version is refused.
    r = a.post(f"{P}/{p['id']}/boms/{bom['id']}/release", {"lock_version": 1})
    assert r.status_code == 409 and r.json()["code"] == "bom_conflict"
    r = a.post(f"{P}/{p['id']}/boms/{bom['id']}/release", {"lock_version": bom["lock_version"]})
    assert r.status_code == 200, r.text
    released = r.json()
    assert released["status"] == "released" and not released["editable"]
    assert released["released_by_name"] == "a"
    assert all(ln["price"]["captured_at"] for ln in released["lines"])
    frozen = {k: released[k] for k in ("lines", "totals")}

    # Later changes in the catalogue and in prices do not change the released BOM.
    a.post(
        f"{S}/offers/{s['mod_offer']['id']}/replace",
        {"unit_price": "9999", "source": "New list"},
    )
    nv = a.post(f"{C}/products/{s['mod'][0]}/versions").json()["versions"][0]
    vurl = f"{C}/products/{s['mod'][0]}/versions/{nv['id']}"
    a.patch(vurl, {"source_reference": "Datasheet rev B"})
    assert a.post(vurl + "/submit").status_code == 200
    assert s["approver"].post(vurl + "/approve", {}).status_code == 200
    again = a.get(f"{P}/{p['id']}/boms/{bom['id']}").json()
    assert again["totals"] == frozen["totals"]
    # Everything on each line is unchanged; only the live status of v1 now reads "retired".
    strip = lambda lines: [{**ln, "spec_version_status": None} for ln in lines]  # noqa: E731
    assert strip(again["lines"]) == strip(frozen["lines"])
    assert again["lines"][0]["spec_version_status"] == "retired"
    # The database refuses changes to released lines, headers and snapshots.
    eng = create_engine(clean_db)
    try:
        with eng.connect() as conn:
            for sql in (
                "UPDATE bom_lines SET quantity = 1",
                "UPDATE bom_headers SET notes = 'x' WHERE status = 'released'",
                "DELETE FROM bom_price_snapshots",
                "DELETE FROM bom_lines",
            ):
                with pytest.raises(DBAPIError):
                    conn.execute(text(sql))
                conn.rollback()
    finally:
        eng.dispose()

    # Editing means a new draft that supersedes the released one on release.
    r = a.post(f"{P}/{p['id']}/boms/{bom['id']}/copy")
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["bom_number"] == 2 and draft["supersedes_bom_id"] == bom["id"]
    codes = {i["code"] for i in draft["issues"]}
    # The copied lines still point at v1, which is now retired, and the old offer expired.
    assert "line_version_not_approved" in codes and "offer_not_current" in codes
    assert a.post(f"{P}/{p['id']}/revisions/1/boms", {"currency_code": "INR"}).json()["code"] == (
        "bom_draft_exists"
    )
    lst = a.get(f"{P}/{p['id']}/boms").json()
    assert [(x["bom_number"], x["status"]) for x in lst] == [(2, "draft"), (1, "released")]


@pytest.mark.db
def test_manual_lines_currency_and_checks(new_client: Callable[[], Client]) -> None:
    s = _ready(new_client)
    a, p = s["owner"], s["project"]
    bom = _create(a, p)
    # Add a hand-picked catalogue item; unapproved versions are refused.
    draft = _product(a, None, "string_inverter", "Draft Inv", INVERTER_SPEC)
    url = f"{P}/{p['id']}/boms/{bom['id']}/lines"
    r = a.post(
        url,
        {
            "lock_version": bom["lock_version"],
            "product_id": draft[0],
            "spec_version_id": draft[1],
            "quantity": "1",
        },
    )
    assert r.status_code == 422 and r.json()["code"] == "spec_not_approved"
    r = a.post(
        url,
        {
            "lock_version": bom["lock_version"],
            "product_id": s["inv"][0],
            "spec_version_id": s["inv"][1],
            "quantity": "1",
        },
    )
    bom = r.json()
    assert r.status_code == 201 and len(bom["lines"]) == 3
    assert "inverter_mismatch" in {i["code"] for i in bom["issues"]}
    extra = bom["lines"][2]
    r = a.c.delete(f"{url}/{extra['id']}?lock_version={bom['lock_version']}", headers=a._h())
    bom = r.json()
    assert "inverter_mismatch" not in {i["code"] for i in bom["issues"]}
    # A typed price in another currency needs an exchange rate.
    mod = bom["lines"][0]
    bom = _patch_line(
        a,
        p,
        bom,
        mod,
        price_source="manual",
        manual_unit_price="140",
        manual_currency_code="USD",
        manual_price_reference="Quote Q-17",
        tax_rate_percent="12",
    )
    assert "fx_rate_missing" in {i["code"] for i in bom["issues"]}
    bom = _patch_line(a, p, bom, bom["lines"][0], fx_rate="84.5", fx_source="RBI ref 30 Nov")
    pr = bom["lines"][0]["price"]
    assert Decimal(pr["unit_net"]) == Decimal("11830.00") and pr["reference"] == "Quote Q-17"
    # Viewer reads only; another organization sees nothing.
    b = signup(new_client, "b@example.com", "Org B")
    assert b.get(f"{P}/{p['id']}/boms/{bom['id']}").status_code == 404
    pb = _project(b)
    r = b.post(f"{P}/{pb['id']}/revisions/1/boms", {"currency_code": "INR"})
    assert r.status_code == 201 and r.json()["lines"] == []
    r_b = r.json()
    r = b.c.patch(
        f"{P}/{pb['id']}/boms/{r.json()['id']}",
        json={"lock_version": 1, "notes": "x"},
        headers=b._h(),
    )
    assert r.status_code == 200
    r = b.post(f"{P}/{pb['id']}/boms/{bom['id']}/release", {"lock_version": 1})
    assert r.status_code == 404
    # Org B cannot put our private product on its BOM.
    r = b.post(
        f"{P}/{pb['id']}/boms/{r_b['id']}/lines",
        {
            "lock_version": 2,
            "product_id": s["mod"][0],
            "spec_version_id": s["mod"][1],
            "quantity": "1",
        },
    )
    assert r.status_code in (404, 422), r.text
    viewer = join(new_client, invite(a, "v@example.com", "viewer"), "Viewer")
    assert viewer.get(f"{P}/{p['id']}/boms/{bom['id']}").status_code == 200
    r = viewer.post(
        f"{P}/{p['id']}/boms/{bom['id']}/tax",
        {"lock_version": bom["lock_version"], "tax_rate_percent": "5"},
    )
    assert r.status_code == 403


@pytest.mark.db
def test_failed_or_stale_check_blocks_release(new_client: Callable[[], Client]) -> None:
    s = _ready(new_client)
    a, p = s["owner"], s["project"]
    bad = _body(s["inv"], mppts=[{"mppt": 1, "modules_per_string": 22, "strings": 1}])
    assert a.post(f"{P}/{p['id']}/revisions/1/string-checks", bad).json()["status"] == "fail"
    bom = _create(a, p)
    codes = {i["code"] for i in bom["issues"]}
    assert "string_check_not_passed" in codes
    # Without a currency in the request, the project's currency is used.
    a.c.delete(f"{P}/{p['id']}/boms/{bom['id']}?lock_version={bom['lock_version']}", headers=a._h())
    r = a.post(f"{P}/{p['id']}/revisions/1/boms", {})
    assert r.status_code == 201 and r.json()["currency_code"] == "INR"
