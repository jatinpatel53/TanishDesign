"""Procurement: purchase requests, supplier quotes, purchase orders and receiving (Phase 7.5)."""

from collections.abc import Callable

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup

INV = "/api/v1/inventory"
P = "/api/v1/procurement"
S = "/api/v1/sourcing"


def _setup(new_client: Callable[[], Client]) -> dict:
    owner = signup(new_client, "a@example.com", "Org A")
    wh = owner.post(f"{INV}/warehouses", {"code": "PUNE", "name": "Pune store"}).json()["id"]
    wh2 = owner.post(f"{INV}/warehouses", {"code": "MUM", "name": "Mumbai yard"}).json()["id"]
    cable = owner.post(
        f"{INV}/items", {"sku": "CAB-4", "name": "DC cable 4 sq mm", "unit_code": "m"}
    )
    mc4 = owner.post(f"{INV}/items", {"sku": "MC4", "name": "MC4 connector pair"})
    assert cable.status_code == 201 and mc4.status_code == 201
    sun = owner.post(f"{S}/suppliers", {"name": "Sun Traders"}).json()["id"]
    volt = owner.post(f"{S}/suppliers", {"name": "Volt Distributors"}).json()["id"]
    return {
        "owner": owner, "wh": wh, "wh2": wh2, "cable": cable.json()["id"],
        "mc4": mc4.json()["id"], "sun": sun, "volt": volt,
    }  # fmt: skip


def _invariants(db_url: str) -> None:
    """Each order line's received quantity equals the stock receipts (and reversals) for it."""
    with create_engine(db_url).connect() as c:
        bad = c.execute(
            text(
                """
                SELECT l.id FROM purchase_order_lines l
                LEFT JOIN (SELECT purchase_order_line_id AS lid, sum(quantity) AS q
                           FROM stock_movements GROUP BY 1) m ON m.lid = l.id
                WHERE l.received_quantity <> coalesce(m.q, 0)
                   OR l.received_quantity > l.quantity OR l.received_quantity < 0
                """
            )
        ).all()
    assert bad == []


@pytest.mark.db
def test_request_quote_order_receive(new_client: Callable[[], Client], clean_db: str) -> None:
    s = _setup(new_client)
    owner = s["owner"]
    eng = join(new_client, invite(owner, "eng@example.com", "engineer"), "Esha Engineer")
    buyer = join(new_client, invite(owner, "buy@example.com", "procurement"), "Bala Buyer")
    viewer = join(new_client, invite(owner, "view@example.com", "viewer"), "Vik Viewer")

    body = {
        "title": "Cables for the Patel rooftop",
        "lines": [
            {"item_id": s["cable"], "quantity": "200"},
            {"item_id": s["mc4"], "quantity": "20", "note": "Stäubli or equal"},
        ],
    }
    assert viewer.post(f"{P}/requests", body).status_code == 403
    dup = {**body, "lines": [body["lines"][0], body["lines"][0]]}
    assert eng.post(f"{P}/requests", dup).status_code == 422
    r = eng.post(f"{P}/requests", body)
    assert r.status_code == 201, r.text
    pr = r.json()
    assert pr["code"] == "PR-0001" and pr["status"] == "draft" and len(pr["lines"]) == 2
    rid = pr["id"]
    cable_line = next(ln["id"] for ln in pr["lines"] if ln["item_sku"] == "CAB-4")
    mc4_line = next(ln["id"] for ln in pr["lines"] if ln["item_sku"] == "MC4")

    # Drafts can be edited by the requester; quotes need a submitted request.
    r = eng.patch(f"{P}/requests/{rid}", {"needed_by": "2026-12-20"})
    assert r.status_code == 200 and r.json()["needed_by"] == "2026-12-20"
    assert buyer.post(f"{P}/requests/{rid}/quotes", {"supplier_id": s["sun"]}).status_code == 409
    assert buyer.patch(f"{P}/requests/{rid}", {"title": "Mine now"}).status_code == 403
    r = eng.post(f"{P}/requests/{rid}/submit")
    assert r.status_code == 200 and r.json()["status"] == "submitted"
    assert eng.patch(f"{P}/requests/{rid}", {"title": "Late"}).json()["code"] == "not_draft"
    # The database also refuses line changes once submitted, whatever the code path.
    with create_engine(clean_db).connect() as c, pytest.raises(DBAPIError):
        c.execute(
            text("UPDATE purchase_request_lines SET quantity = 1 WHERE id = :i"), {"i": mc4_line}
        )

    # Only owners and admins approve.
    assert eng.post(f"{P}/requests/{rid}/approve", {}).status_code == 403
    assert buyer.post(f"{P}/requests/{rid}/approve", {}).status_code == 403

    # Quotes from two suppliers; each prices what it can.
    for sup in (s["sun"], s["volt"]):
        assert buyer.post(f"{P}/requests/{rid}/quotes", {"supplier_id": sup}).status_code == 201
    r = buyer.post(f"{P}/requests/{rid}/quotes", {"supplier_id": s["sun"]})
    assert r.status_code == 409 and r.json()["code"] == "quote_exists"
    quotes = {
        q["supplier_name"]: q["id"] for q in buyer.get(f"{P}/requests/{rid}").json()["quotes"]
    }
    r = buyer.post(
        f"{P}/quotes/{quotes['Sun Traders']}/record",
        {"supplier_reference": "Q-77", "valid_until": "2026-12-31", "lines": [
            {"request_line_id": cable_line, "unit_price": "42.50", "lead_time_days": 3},
            {"request_line_id": mc4_line, "unit_price": "95"},
        ]},
    )  # fmt: skip
    assert r.status_code == 200, r.text
    r = buyer.post(
        f"{P}/quotes/{quotes['Volt Distributors']}/record",
        {"lines": [{"request_line_id": cable_line, "unit_price": "39.90"}]},
    )
    assert r.status_code == 200, r.text
    detail = r.json()
    by_name = {q["supplier_name"]: q for q in detail["quotes"]}
    assert by_name["Sun Traders"]["total"] == "10400.00"  # 200 x 42.50 + 20 x 95
    assert (
        by_name["Volt Distributors"]["total"] == "7980.00"
        and by_name["Volt Distributors"]["quoted_lines"] == 1
    )
    best = {ln["item_sku"]: ln["best_quote_id"] for ln in detail["lines"]}
    assert best == {"CAB-4": quotes["Volt Distributors"], "MC4": quotes["Sun Traders"]}

    # Ordering needs approval.
    r = buyer.post(f"{P}/quotes/{quotes['Volt Distributors']}/order", {"warehouse_id": s["wh"]})
    assert r.status_code == 409 and r.json()["code"] == "not_approved"
    r = owner.post(f"{P}/requests/{rid}/approve", {"note": "OK within budget"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert r.json()["decided_by_name"]

    key = "po-test-key-0001"
    r = buyer.post(
        f"{P}/quotes/{quotes['Volt Distributors']}/order",
        {"warehouse_id": s["wh"], "expected_date": "2026-12-10", "idempotency_key": key},
    )
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["code"] == "PO-0001" and po["status"] == "draft" and po["total"] == "7980.00"
    assert po["request_code"] == "PR-0001" and len(po["lines"]) == 1
    replay = buyer.post(
        f"{P}/quotes/{quotes['Volt Distributors']}/order",
        {"warehouse_id": s["wh"], "idempotency_key": key},
    )
    assert replay.status_code == 201 and replay.json()["id"] == po["id"]
    r = buyer.post(f"{P}/quotes/{quotes['Volt Distributors']}/order", {"warehouse_id": s["wh"]})
    assert r.status_code == 409 and r.json()["code"] == "quote_ordered"
    assert buyer.get(f"{P}/requests/{rid}").json()["status"] == "ordered"
    # Second supplier for the connectors.
    po2 = buyer.post(f"{P}/quotes/{quotes['Sun Traders']}/order", {"warehouse_id": s["wh2"]}).json()
    assert po2["code"] == "PO-0002" and len(po2["lines"]) == 2

    # Receiving: only issued orders; never more than outstanding.
    oid, line = po["id"], po["lines"][0]["id"]
    r = buyer.post(f"{P}/orders/{oid}/receive", {"lines": [{"line_id": line, "quantity": "50"}]})
    assert r.status_code == 409 and r.json()["code"] == "order_not_open"
    assert buyer.post(f"{P}/orders/{oid}/issue").json()["status"] == "issued"
    assert buyer.patch(f"{P}/orders/{oid}", {"notes": "x"}).json()["code"] == "not_draft"
    store = join(new_client, invite(owner, "wh@example.com", "warehouse"), "Wasim Warehouse")
    rk = "rcv-test-key-0001"
    r = store.post(
        f"{P}/orders/{oid}/receive",
        {
            "lines": [{"line_id": line, "quantity": "120"}],
            "reference": "DC-501",
            "idempotency_key": rk,
        },
    )
    assert r.status_code == 201, r.text
    got = r.json()
    assert got["status"] == "partially_received" and got["received_percent"] == 60
    assert (
        got["lines"][0]["received_quantity"] == "120.000"
        and got["lines"][0]["outstanding"] == "80.000"
    )
    again = store.post(
        f"{P}/orders/{oid}/receive",
        {"lines": [{"line_id": line, "quantity": "120"}], "idempotency_key": rk},
    )
    assert again.json()["lines"][0]["received_quantity"] == "120.000"
    r = store.post(f"{P}/orders/{oid}/receive", {"lines": [{"line_id": line, "quantity": "81"}]})
    assert r.status_code == 409 and r.json()["code"] == "over_receipt"
    item = owner.get(f"{INV}/items/{s['cable']}").json()
    assert item["on_hand"] == "120.000"
    ledger = owner.get(f"{INV}/movements?item_id={s['cable']}").json()["items"]
    assert ledger[0]["reference"] == "DC-501" and ledger[0]["unit_cost"] == "39.900000"

    r = store.post(f"{P}/orders/{oid}/receive", {"lines": [{"line_id": line, "quantity": "80"}]})
    assert r.json()["status"] == "received" and r.json()["received_percent"] == 100
    # A receipt reversed in Inventory comes off the order as well.
    last = owner.get(f"{INV}/movements?item_id={s['cable']}").json()["items"][0]
    r = owner.post(f"{INV}/movements/{last['id']}/reverse", {"note": "Damaged drum sent back"})
    assert r.status_code == 201, r.text
    o = buyer.get(f"{P}/orders/{oid}").json()
    assert o["status"] == "partially_received" and o["lines"][0]["received_quantity"] == "120.000"
    assert [x["kind"] for x in o["receipts"]] == ["reversal", "receipt", "receipt"]
    # Stock was received, so it cannot be cancelled; it can be closed short.
    r = buyer.post(f"{P}/orders/{oid}/cancel", {"note": "No longer needed"})
    assert r.status_code == 409
    r = buyer.post(f"{P}/orders/{oid}/close", {"note": "Supplier out of stock"})
    assert r.status_code == 200 and r.json()["status"] == "closed"
    r = store.post(f"{P}/orders/{oid}/receive", {"lines": [{"line_id": line, "quantity": "1"}]})
    assert r.status_code == 409

    # The database owns received quantities.
    with create_engine(clean_db).connect() as c, pytest.raises(DBAPIError):
        c.execute(
            text("UPDATE purchase_order_lines SET received_quantity = 0 WHERE id = :i"), {"i": line}
        )
    # Draft orders cancel cleanly.
    assert (
        buyer.post(f"{P}/orders/{po2['id']}/cancel", {"note": "Changed supplier"}).json()["status"]
        == "cancelled"
    )
    open_orders = buyer.get(f"{P}/orders?status=open").json()
    assert open_orders == []
    assert [x["code"] for x in buyer.get(f"{P}/orders").json()] == ["PO-0002", "PO-0001"]
    _invariants(clean_db)


@pytest.mark.db
def test_direct_orders_rules_and_tenancy(new_client: Callable[[], Client], clean_db: str) -> None:
    s = _setup(new_client)
    owner = s["owner"]
    admin = join(new_client, invite(owner, "adm@example.com", "admin"), "Anu Admin")
    eng = join(new_client, invite(owner, "eng@example.com", "engineer"), "Esha Engineer")

    # Four eyes: an admin cannot approve their own request; rejecting needs a reason.
    rid = admin.post(
        f"{P}/requests", {"title": "Spares", "lines": [{"item_id": s["mc4"], "quantity": "5"}]}
    ).json()["id"]
    admin.post(f"{P}/requests/{rid}/submit")
    r = admin.post(f"{P}/requests/{rid}/approve", {})
    assert r.status_code == 403 and r.json()["code"] == "own_request"
    assert owner.post(f"{P}/requests/{rid}/reject", {}).status_code == 422
    r = owner.post(f"{P}/requests/{rid}/reject", {"note": "Use stock in Mumbai"})
    assert r.json()["status"] == "rejected"
    assert owner.post(f"{P}/requests/{rid}/approve", {}).status_code == 409
    rid2 = eng.post(
        f"{P}/requests", {"title": "Spare", "lines": [{"item_id": s["mc4"], "quantity": "1"}]}
    ).json()["id"]
    assert eng.post(f"{P}/requests/{rid2}/cancel", {}).json()["status"] == "cancelled"
    assert [x["code"] for x in owner.get(f"{P}/requests?status=open").json()] == []

    # A direct order without a request.
    body = {
        "supplier_id": s["sun"], "warehouse_id": s["wh"],
        "lines": [{"item_id": s["cable"], "quantity": "10", "unit_price": "40"},
                  {"item_id": s["mc4"], "quantity": "4", "unit_price": "99.5"}],
    }  # fmt: skip
    assert eng.post(f"{P}/orders", body).status_code == 403
    r = admin.post(f"{P}/orders", body)
    assert r.status_code == 201, r.text
    oid = r.json()["id"]
    assert r.json()["total"] == "798.00"
    r = admin.patch(
        f"{P}/orders/{oid}",
        {"lines": [{"item_id": s["cable"], "quantity": "12", "unit_price": "40"}]},
    )
    assert r.status_code == 200 and r.json()["total"] == "480.00"
    admin.post(f"{P}/orders/{oid}/issue")
    line = admin.get(f"{P}/orders/{oid}").json()["lines"][0]["id"]
    r = admin.post(
        f"{P}/orders/{oid}/receive",
        {"warehouse_id": s["wh2"], "lines": [{"line_id": line, "quantity": "12"}]},
    )
    assert r.json()["status"] == "received" and r.json()["receipts"][0]["warehouse_code"] == "MUM"
    # A received order cannot be closed or cancelled.
    assert admin.post(f"{P}/orders/{oid}/close", {"note": "done now"}).status_code == 409

    # Another company sees none of it and cannot use these suppliers or items.
    other = signup(new_client, "b@example.com", "Org B")
    assert other.get(f"{P}/orders/{oid}").status_code == 404
    assert other.get(f"{P}/requests/{rid}").status_code == 404
    assert other.get(f"{P}/orders").json() == []
    owh = other.post(f"{INV}/warehouses", {"code": "B1", "name": "B store"}).json()["id"]
    r = other.post(
        f"{P}/orders",
        {"supplier_id": s["sun"], "warehouse_id": owh,
         "lines": [{"item_id": s["cable"], "quantity": "1", "unit_price": "1"}]},
    )  # fmt: skip
    assert r.status_code == 422
    _invariants(clean_db)
