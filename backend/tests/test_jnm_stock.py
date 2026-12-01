"""JNM stock: the platform owner decides which companies see it, JNM decides which items and at
what price, granted companies can price BOM lines from it, and revoking takes it away again."""

from collections.abc import Callable
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, org_id, signup
from tests.test_billing import _make_admin
from tests.test_boms import P, _create, _patch_line, _ready

INV = "/api/v1/inventory"
J = "/api/v1/jnm-stock"
PJ = "/api/v1/platform/jnm-stock"


def _bom(a: Client, p: dict, bom_id: str) -> dict:
    return a.get(f"{P}/{p['id']}/boms/{bom_id}").json()


@pytest.mark.db
def test_jnm_stock_access_and_bom_pricing(new_client: Callable[[], Client], clean_db: str) -> None:
    s = _ready(new_client)  # Org A: module offers at 11500 and 11200 (before tax)
    a, p = s["owner"], s["project"]
    mod_product = s["mod"][0]
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(clean_db, staff)
    j = signup(new_client, "jnm@example.com", "JNM Solar")
    a_org = org_id(a)
    j_org = org_id(j)
    # JNM's items are matched to BOM lines by catalogue product, so it lives in the shared
    # (global) catalogue.
    with create_engine(clean_db).begin() as c:
        c.execute(
            text(
                "UPDATE products SET owner_organization_id = NULL, lifecycle_status = 'active' "
                "WHERE id = :p"
            ),
            {"p": mod_product},
        )

    wh = j.post(f"{INV}/warehouses", {"code": "VAPI", "name": "Vapi store"}).json()["id"]
    item = j.post(f"{INV}/items", {"product_id": mod_product, "sku": "JNM-TIGER-550"}).json()
    plain = j.post(f"{INV}/items", {"sku": "CABLE-4", "name": "Cable 4 sq mm"}).json()
    r = j.post(
        f"{INV}/movements",
        {"warehouse_id": wh, "item_id": item["id"], "kind": "receipt", "quantity": "20"},
    )
    assert r.status_code == 201, r.text

    # Before the platform owner names JNM's company, nobody can share.
    r = j.patch(f"{INV}/items/{item['id']}", {"shared": True})
    assert r.status_code == 403 and r.json()["code"] == "not_jnm_source"
    assert a.get(f"{PJ}").status_code == 404  # platform endpoints do not exist for companies
    r = staff.c.put(f"{PJ}/source", json={"organization_id": j_org}, headers=staff._h())
    assert r.status_code == 200 and r.json()["source_name"] == "JNM Solar", r.text
    r = j.patch(f"{INV}/items/{plain['id']}", {"shared": True})
    assert r.status_code == 422 and r.json()["code"] == "product_required"
    r = j.patch(f"{INV}/items/{item['id']}", {"shared": True, "partner_price": "10900"})
    assert r.status_code == 200 and r.json()["shared"] is True, r.text
    assert j.get(f"{J}/status").json() == {"available": True, "is_source": True}

    # Org A has no access yet: nothing shows, and BOMs start on the supplier offer.
    assert a.get(f"{J}/status").json() == {"available": False, "is_source": False}
    r = a.get(J)
    assert r.status_code == 403 and r.json()["code"] == "jnm_stock_not_granted"
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(text("UPDATE inventory_items SET shared = true WHERE sku = 'CABLE-4'"))

    # Granted: Org A sees the shared item with its stock and price, never the unshared one.
    r = staff.post(f"{PJ}/companies/{a_org}/grant", {"note": "Pilot partner"})
    assert r.status_code == 201, r.text
    row = next(c for c in r.json()["companies"] if c["organization_id"] == a_org)
    assert row["granted"] and row["granted_by_name"] == "ops"
    assert staff.post(f"{PJ}/companies/{a_org}/grant", {}).status_code == 409
    stock = a.get(J).json()
    assert [(x["sku"], Decimal(x["on_hand"]), Decimal(x["unit_price"])) for x in stock] == [
        ("JNM-TIGER-550", Decimal(20), Decimal(10900))
    ]
    assert a.get(f"{J}?q=nothing-like-this").json() == []
    # Org A cannot change JNM's items.
    assert a.patch(f"{INV}/items/{item['id']}", {"shared": False}).status_code == 404

    # A new BOM starts the module line on JNM stock: cheaper and enough on hand (16 needed).
    bom = _create(a, p)
    mod = bom["lines"][0]
    assert mod["price_source"] == "jnm_inventory" and mod["jnm_item_id"] == item["id"]
    opts = a.get(f"{P}/{p['id']}/boms/{bom['id']}/lines/{mod['id']}/offers").json()
    jopt = [o for o in opts if o["kind"] == "jnm_inventory"]
    assert len(jopt) == 1 and Decimal(jopt[0]["on_hand"]) == 20
    r = a.post(
        f"{P}/{p['id']}/boms/{bom['id']}/tax",
        {"lock_version": bom["lock_version"], "tax_rate_percent": "12"},
    )
    bom = r.json()
    assert bom["issues"] == [], bom["issues"]
    assert bom["lines"][0]["price"]["reference"] == "JNM stock · JNM-TIGER-550"
    assert Decimal(bom["lines"][0]["price"]["net"]) == Decimal("174400.00")  # 16 x 10900

    # Less stock than needed is a warning, not a block.
    r = j.post(
        f"{INV}/movements",
        {"warehouse_id": wh, "item_id": item["id"], "kind": "issue", "quantity": "10"},
    )
    assert r.status_code == 201, r.text
    issues = _bom(a, p, bom["id"])["issues"]
    assert [(i["code"], i["blocking"]) for i in issues] == [("jnm_stock_short", False)]

    # Revoked: the price disappears and release is blocked until another price is chosen.
    r = staff.post(f"{PJ}/companies/{a_org}/revoke", {})
    assert r.status_code == 200, r.text
    assert a.get(J).status_code == 403
    bom = _bom(a, p, bom["id"])
    assert {i["code"] for i in bom["issues"]} == {"jnm_stock_unavailable"}
    assert bom["lines"][0]["price"] is None
    r = a.c.patch(
        f"{P}/{p['id']}/boms/{bom['id']}/lines/{bom['lines'][0]['id']}",
        json={"lock_version": bom["lock_version"], "jnm_item_id": item["id"]},
        headers=a._h(),
    )
    assert r.status_code == 422 and r.json()["code"] == "unknown_jnm_item"
    assert staff.post(f"{PJ}/companies/{a_org}/revoke", {}).status_code == 404

    # Granted again, the line can be priced from JNM and the price is frozen at release.
    assert staff.post(f"{PJ}/companies/{a_org}/grant", {}).status_code == 201
    bom = _patch_line(a, p, bom, bom["lines"][0], quantity="10")
    r = a.post(f"{P}/{p['id']}/boms/{bom['id']}/release", {"lock_version": bom["lock_version"]})
    assert r.status_code == 422  # roof layout has 16 modules
    bom = _patch_line(a, p, _bom(a, p, bom["id"]), bom["lines"][0], quantity="16")
    r = a.post(f"{P}/{p['id']}/boms/{bom['id']}/release", {"lock_version": bom["lock_version"]})
    assert r.status_code == 200, r.text
    rel = r.json()
    assert rel["lines"][0]["price"]["source_type"] == "jnm_inventory"
    # JNM changing its price later does not change the released BOM.
    j.patch(f"{INV}/items/{item['id']}", {"partner_price": "1"})
    assert _bom(a, p, bom["id"])["totals"] == rel["totals"]

    # History keeps both grants; grants are never deleted.
    hist = staff.get(PJ).json()["history"]
    assert len(hist) == 2 and hist[1]["revoked_by_name"] == "ops"
    with pytest.raises(DBAPIError), create_engine(clean_db).begin() as c:
        c.execute(text("DELETE FROM jnm_stock_access"))
    with create_engine(clean_db).begin() as c:
        acts = c.execute(
            text("SELECT action FROM audit_events WHERE action LIKE 'jnm_stock.%' ORDER BY 1")
        ).scalars()
        assert sorted(set(acts)) == [
            "jnm_stock.access_granted",
            "jnm_stock.access_revoked",
            "jnm_stock.source_set",
        ]
