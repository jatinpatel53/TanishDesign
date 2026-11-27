"""Sourcing: suppliers, offers, price immutability and history, no overlapping prices,
roles and tenant boundaries. Prices never touch technical product data."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup
from tests.test_catalogue import sql

C = "/api/v1/catalogue"
S = "/api/v1/sourcing"


def days(n: int) -> str:
    """An ISO timestamp n days from now, so the tests never depend on today's date."""
    return (datetime.now(UTC) + timedelta(days=n)).isoformat()


@dataclass
class Shop:
    owner: Client
    buyer: Client  # procurement
    engineer: Client
    product: dict[str, Any]


@pytest.fixture
def shop(new_client: Callable[[], Client]) -> Shop:
    owner = signup(new_client, "owner@example.com", "Sun Traders")
    buyer = join(new_client, invite(owner, "buyer@example.com", "procurement"), "Buyer")
    eng = join(new_client, invite(owner, "eng@example.com", "engineer"), "Eng")
    m = owner.post(f"{C}/manufacturers", {"name": "Waaree"}).json()
    p = owner.post(
        f"{C}/products",
        {
            "category_code": "pv_module",
            "manufacturer_id": m["id"],
            "model": "WS-540",
            "mpn": "WS540",
        },
    ).json()
    return Shop(owner, buyer, eng, p)


def supplier(cl: Client, name: str = "Gujarat Solar Distributors") -> str:
    r = cl.post(
        f"{S}/suppliers",
        {
            "name": name,
            "country_code": "IN",
            "gstin": "24ABCDE1234F1Z5",
            "phone": "+91 79 1234 5678",
        },
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def offer(cl: Client, sid: str, pid: str, **extra: Any) -> Any:
    body = {
        "supplier_id": sid,
        "product_id": pid,
        "region_code": "IN-GJ",
        "currency_code": "INR",
        "unit_price": "11250.50",
        "moq": "31",
        "lead_time_days": 7,
        "availability_status": "in_stock",
        "source": "Quote Q-1042",
        **extra,
    }
    return cl.post(f"{S}/offers", body)


@pytest.mark.db
def test_supplier_crud_and_duplicates(shop: Shop) -> None:
    sid = supplier(shop.buyer)
    r = shop.buyer.post(f"{S}/suppliers", {"name": "gujarat  solar distributors"})
    assert r.status_code == 409 and r.json()["details"]["existing_supplier_id"] == sid
    r = shop.buyer.post(f"{S}/suppliers", {"name": "X", "gstin": "bad"})
    assert r.status_code == 422
    r = shop.buyer.patch(f"{S}/suppliers/{sid}", {"status": "inactive", "notes": "  "})
    assert r.status_code == 200 and r.json()["status"] == "inactive" and r.json()["notes"] is None
    assert shop.engineer.get(f"{S}/suppliers").json() == []
    names = [s["name"] for s in shop.engineer.get(f"{S}/suppliers?include_inactive=true").json()]
    assert names == ["Gujarat Solar Distributors"]
    # Engineers can read but not change sourcing data.
    assert shop.engineer.post(f"{S}/suppliers", {"name": "Y"}).status_code == 403
    assert shop.engineer.patch(f"{S}/suppliers/{sid}", {"name": "Y"}).status_code == 403
    # An inactive supplier gets no new offers.
    r = offer(shop.buyer, sid, shop.product["id"])
    assert r.status_code == 422 and r.json()["code"] == "supplier_inactive"


@pytest.mark.db
def test_offer_exact_price_and_no_spec_change(shop: Shop, clean_db: str) -> None:
    sid = supplier(shop.buyer)
    before = shop.owner.get(f"{C}/products/{shop.product['id']}").json()
    r = offer(shop.buyer, sid, shop.product["id"], unit_price="0.1234565")
    assert r.status_code == 422  # more than 6 decimal places
    r = offer(shop.buyer, sid, shop.product["id"], unit_price=11250.5, region_code="Gujarat")
    assert r.status_code == 422
    r = offer(shop.buyer, sid, shop.product["id"])
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["unit_price"] == "11250.5" and o["moq"] == "31" and o["state"] == "current"
    assert o["product"]["model"] == "WS-540" and o["supplier"]["scope"] == "organization"
    after = shop.owner.get(f"{C}/products/{shop.product['id']}").json()
    assert after == before  # prices never touch the product or its specification
    page = shop.engineer.get(f"{S}/offers?product_id={shop.product['id']}").json()
    assert [i["id"] for i in page["items"]] == [o["id"]]
    # The database refuses price edits and deletes even if the API had a bug.
    with pytest.raises(DBAPIError):
        sql(clean_db, "UPDATE supplier_offers SET unit_price = 1 WHERE id = :i", i=o["id"])
    with pytest.raises(DBAPIError):
        sql(clean_db, "DELETE FROM supplier_offers WHERE id = :i", i=o["id"])
    # Price is not a patchable field; other terms are.
    assert shop.buyer.patch(f"{S}/offers/{o['id']}", {"unit_price": "1"}).status_code == 422
    r = shop.buyer.patch(
        f"{S}/offers/{o['id']}", {"lead_time_days": 21, "availability_status": "limited"}
    )
    assert r.status_code == 200 and r.json()["lead_time_days"] == 21
    assert shop.engineer.patch(f"{S}/offers/{o['id']}", {"lead_time_days": 1}).status_code == 403


@pytest.mark.db
def test_no_overlapping_prices_and_replacement_history(shop: Shop) -> None:
    sid = supplier(shop.buyer)
    pid = shop.product["id"]
    first = offer(shop.buyer, sid, pid, valid_from=days(-300)).json()
    r = offer(shop.buyer, sid, pid, valid_from=days(-100))
    assert r.status_code == 409 and r.json()["code"] == "offer_overlap"
    assert r.json()["details"]["existing_offer_id"] == first["id"]
    # Another region or currency is a separate price line.
    assert offer(shop.buyer, sid, pid, region_code="IN").status_code == 201
    assert offer(shop.buyer, sid, pid, currency_code="USD", unit_price="135").status_code == 201

    r = shop.buyer.post(
        f"{S}/offers/{first['id']}/replace",
        {
            "unit_price": "10990",
            "source": "Price list Dec 2026",
            "valid_from": days(-10),
        },
    )
    assert r.status_code == 201, r.text
    second = r.json()
    assert second["replaces_offer_id"] == first["id"] and second["unit_price"] == "10990"
    assert second["moq"] == "31" and second["region_code"] == "IN-GJ"
    old = shop.buyer.get(f"{S}/offers/{first['id']}").json()
    assert old["valid_to"] == second["valid_from"] and old["replaced_by_offer_id"] == second["id"]
    # Each offer is replaced at most once; the new price must start after the old one.
    r = shop.buyer.post(f"{S}/offers/{first['id']}/replace", {"unit_price": "1", "source": "x"})
    assert r.status_code == 409 and r.json()["code"] == "already_replaced"
    r = shop.buyer.post(
        f"{S}/offers/{second['id']}/replace",
        {"unit_price": "1", "source": "x", "valid_from": days(-20)},
    )
    assert r.status_code == 422
    third = shop.buyer.post(
        f"{S}/offers/{second['id']}/replace",
        {"unit_price": "10800", "source": "Quote Q-2001", "valid_from": days(30)},
    ).json()
    hist = shop.engineer.get(f"{S}/offers/{second['id']}/history").json()
    assert [h["unit_price"] for h in hist] == ["10800", "10990", "11250.5"]
    assert [h["state"] for h in hist] == ["scheduled", "current", "expired"]
    ids = {i["id"] for i in shop.buyer.get(f"{S}/offers?product_id={pid}").json()["items"]}
    assert second["id"] in ids and first["id"] not in ids and third["id"] not in ids
    expired = shop.buyer.get(f"{S}/offers?state=expired").json()["items"]
    assert [i["id"] for i in expired] == [first["id"]]
    # Ending an offer early cannot make it end before it starts.
    r = shop.buyer.patch(f"{S}/offers/{third['id']}", {"valid_to": days(20)})
    assert r.status_code == 422


@pytest.mark.db
def test_sourcing_tenant_boundaries(
    shop: Shop, new_client: Callable[[], Client], clean_db: str
) -> None:
    sid = supplier(shop.buyer)
    o = offer(shop.buyer, sid, shop.product["id"]).json()
    b = signup(new_client, "b@example.com", "Rival Solar")
    # Another tenant sees none of our suppliers or prices and cannot use them.
    assert b.get(f"{S}/suppliers").json() == []
    assert b.get(f"{S}/suppliers/{sid}").status_code == 404
    assert b.patch(f"{S}/suppliers/{sid}", {"name": "Mine"}).status_code == 404
    assert b.get(f"{S}/offers?state=all").json()["items"] == []
    assert b.get(f"{S}/offers/{o['id']}").status_code == 404
    assert b.get(f"{S}/offers/{o['id']}/history").status_code == 404
    assert b.patch(f"{S}/offers/{o['id']}", {"notes": "x"}).status_code == 404
    assert (
        b.post(f"{S}/offers/{o['id']}/replace", {"unit_price": "1", "source": "x"}).status_code
        == 404
    )
    b_sid = supplier(b, "Rival Supplier")
    r = offer(b, b_sid, shop.product["id"])  # our private product
    assert r.status_code == 422 and r.json()["code"] == "unknown_product"
    assert offer(b, sid, shop.product["id"]).status_code == 404  # our supplier
    # Unknown fields such as organization_id are rejected, never trusted.
    r = offer(b, b_sid, shop.product["id"], organization_id="00000000-0000-0000-0000-000000000000")
    assert r.status_code == 422

    # Platform suppliers and global products: everyone can price them, each privately.
    gs = sql(
        clean_db,
        "INSERT INTO suppliers (name, normalized_name) VALUES ('JNM Direct', 'jnm direct') "
        "RETURNING id",
    )
    cat = sql(clean_db, "SELECT id FROM product_categories WHERE code = 'pv_module'")
    gp = sql(
        clean_db,
        "INSERT INTO products (category_id, model, lifecycle_status) "
        "VALUES (:c, 'Global 600', 'active') RETURNING id",
        c=cat,
    )
    r = shop.owner.patch(f"{S}/suppliers/{gs}", {"name": "Ours"})
    assert r.status_code == 403 and r.json()["code"] == "global_read_only"
    ours = offer(shop.buyer, str(gs), str(gp), unit_price="9000")
    theirs = offer(b, str(gs), str(gp), unit_price="8500")
    assert ours.status_code == theirs.status_code == 201  # same line, separate tenants: no clash
    mine = shop.engineer.get(f"{S}/offers?product_id={gp}").json()["items"]
    assert [i["unit_price"] for i in mine] == ["9000"]
