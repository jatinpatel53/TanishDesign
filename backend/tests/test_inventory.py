"""Inventory: append-only stock movements, transactional balances, never negative (Phase 7.4)."""

import threading
from collections.abc import Callable
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup
from tests.test_engineering import FULL_MODULE, _product

INV = "/api/v1/inventory"


def _setup(new_client: Callable[[], Client]) -> dict:
    owner = signup(new_client, "a@example.com", "Org A")
    prod, _ = _product(owner, None, "pv_module", "Tiger 550", FULL_MODULE)
    whs = {}
    for code, name in (("PUNE", "Pune store"), ("MUM-1", "Mumbai yard")):
        r = owner.post(f"{INV}/warehouses", {"code": code, "name": name, "city": name.split()[0]})
        assert r.status_code == 201, r.text
        whs[code] = r.json()["id"]
    r = owner.post(f"{INV}/items", {"product_id": prod, "sku": "MOD-550", "reorder_level": "50"})
    assert r.status_code == 201, r.text
    return {"owner": owner, "product": prod, "wh": whs, "item": r.json()}


def _on_hand(cl: Client, item_id: str) -> dict[str, str]:
    it = cl.get(f"{INV}/items/{item_id}").json()
    return {b["warehouse_code"]: b["on_hand"] for b in it["balances"]} | {"total": it["on_hand"]}


def _move(cl: Client, **body: object):  # noqa: ANN202
    return cl.post(f"{INV}/movements", body)


def _invariants(db_url: str) -> None:
    """Every balance equals the sum of its movements and the last running balance."""
    with create_engine(db_url).connect() as c:
        bad = c.execute(
            text(
                """
                SELECT b.warehouse_id, b.item_id, b.on_hand, s.total, s.last_after
                FROM stock_balances b
                LEFT JOIN LATERAL (
                    SELECT sum(m.quantity) AS total,
                           (array_agg(m.balance_after ORDER BY m.created_at DESC, m.id DESC))[1]
                               AS last_after
                    FROM stock_movements m
                    WHERE m.warehouse_id = b.warehouse_id AND m.item_id = b.item_id
                ) s ON true
                WHERE b.on_hand <> coalesce(s.total, 0) OR b.on_hand <> coalesce(s.last_after, 0)
                   OR b.on_hand < 0
                """
            )
        ).all()
    assert bad == []


@pytest.mark.db
def test_movements_keep_balances_and_never_go_negative(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    s = _setup(new_client)
    owner, wh, item = s["owner"], s["wh"], s["item"]
    assert item["name"] == "Maker Tiger 550 Tiger 550" and item["on_hand"] == "0"
    assert item["below_reorder"] is True
    # Codes are upper-case; one item per product; unlinked items need a name.
    assert owner.post(f"{INV}/warehouses", {"code": "pune", "name": "x"}).status_code == 422
    assert owner.post(f"{INV}/warehouses", {"code": "PUNE", "name": "x"}).status_code == 409
    r = owner.post(f"{INV}/items", {"product_id": s["product"], "sku": "OTHER"})
    assert r.status_code == 409 and r.json()["code"] == "item_exists"
    assert owner.post(f"{INV}/items", {"sku": "CAB-4"}).status_code == 422
    cable = owner.post(
        f"{INV}/items", {"sku": "CAB-4", "name": "DC cable 4 sq mm", "unit_code": "m"}
    )
    assert cable.status_code == 201 and cable.json()["unit_code"] == "m"

    iid = item["id"]
    r = _move(
        owner, warehouse_id=wh["PUNE"], item_id=iid, kind="receipt", quantity="100",
        unit_cost="11500", currency_code="INR", reference="GRN-001",
    )  # fmt: skip
    assert r.status_code == 201, r.text
    assert r.json()["movements"][0]["balance_after"] == "100.000"
    receipt_id = r.json()["movements"][0]["id"]
    assert (
        _move(owner, warehouse_id=wh["PUNE"], item_id=iid, kind="issue", quantity="30").json()[
            "movements"
        ][0]["quantity"]
        == "-30.000"
    )
    # An issue larger than the stock is refused and changes nothing.
    r = _move(owner, warehouse_id=wh["PUNE"], item_id=iid, kind="issue", quantity="80")
    assert r.status_code == 409 and r.json()["code"] == "insufficient_stock"
    assert _on_hand(owner, iid)["PUNE"] == "70.000"
    # Receipts and issues are positive; adjustments need a reason; costs only on receipts.
    assert (
        _move(owner, warehouse_id=wh["PUNE"], item_id=iid, kind="issue", quantity="-5").status_code
        == 422
    )
    adj = {"warehouse_id": wh["PUNE"], "item_id": iid, "kind": "adjustment", "quantity": "-2"}
    assert owner.post(f"{INV}/movements", adj).status_code == 422
    assert owner.post(f"{INV}/movements", {**adj, "note": "2 broken in storm"}).status_code == 201
    r = _move(
        owner, warehouse_id=wh["PUNE"], item_id=iid, kind="issue", quantity="1",
        unit_cost="1", currency_code="INR",
    )  # fmt: skip
    assert r.status_code == 422

    # Transfers move stock in one transaction, or not at all.
    tr = {"item_id": iid, "from_warehouse_id": wh["PUNE"], "to_warehouse_id": wh["MUM-1"]}
    r = owner.post(f"{INV}/transfers", {**tr, "quantity": "20"})
    assert r.status_code == 201, r.text
    legs = r.json()["movements"]
    assert [m["kind"] for m in legs] == ["transfer_out", "transfer_in"]
    assert legs[0]["transfer_id"] == legs[1]["transfer_id"]
    assert _on_hand(owner, iid) == {"PUNE": "48.000", "MUM-1": "20.000", "total": "68.000"}
    r = owner.post(f"{INV}/transfers", {**tr, "quantity": "49"})
    assert r.status_code == 409 and r.json()["code"] == "insufficient_stock"
    assert _on_hand(owner, iid) == {"PUNE": "48.000", "MUM-1": "20.000", "total": "68.000"}
    same = {**tr, "to_warehouse_id": wh["PUNE"], "quantity": "1"}
    assert owner.post(f"{INV}/transfers", same).status_code == 422

    # A retried request with the same key is posted once.
    rec = {"warehouse_id": wh["MUM-1"], "item_id": iid, "kind": "receipt", "quantity": "5",
           "idempotency_key": "grn-0002-retry"}  # fmt: skip
    r1, r2 = owner.post(f"{INV}/movements", rec), owner.post(f"{INV}/movements", rec)
    assert r1.json()["replayed"] is False and r2.json()["replayed"] is True
    assert r1.json()["movements"][0]["id"] == r2.json()["movements"][0]["id"]
    assert _on_hand(owner, iid)["MUM-1"] == "25.000"

    # Reversal undoes a transfer as a whole; it cannot be repeated or reversed itself.
    r = owner.post(f"{INV}/movements/{legs[1]['id']}/reverse", {"note": "Sent to wrong yard"})
    assert r.status_code == 201, r.text
    assert {m["kind"] for m in r.json()["movements"]} == {"reversal"}
    assert _on_hand(owner, iid) == {"PUNE": "68.000", "MUM-1": "5.000", "total": "73.000"}
    rev_id = r.json()["movements"][0]["id"]
    r = owner.post(f"{INV}/movements/{legs[0]['id']}/reverse", {"note": "again"})
    assert r.status_code == 409 and r.json()["code"] == "already_reversed"
    r = owner.post(f"{INV}/movements/{rev_id}/reverse", {"note": "undo the undo"})
    assert r.status_code == 409 and r.json()["code"] == "cannot_reverse_reversal"
    # Reversing a receipt whose stock was already issued would go negative: refused.
    assert (
        _move(owner, warehouse_id=wh["PUNE"], item_id=iid, kind="issue", quantity="60").status_code
        == 201
    )
    r = owner.post(f"{INV}/movements/{receipt_id}/reverse", {"note": "wrong delivery"})
    assert r.status_code == 409 and r.json()["code"] == "insufficient_stock"

    # The ledger lists newest first and pages; reversed rows point at their reversal.
    page = owner.get(f"{INV}/movements?item_id={iid}&limit=3").json()
    assert len(page["items"]) == 3 and page["next_cursor"]
    rest = owner.get(f"{INV}/movements?item_id={iid}&limit=50&cursor={page['next_cursor']}").json()
    allm = page["items"] + rest["items"]
    assert len(allm) == 9 and len({m["id"] for m in allm}) == 9
    assert next(m for m in allm if m["id"] == legs[1]["id"])["reversed_by_id"]
    assert all(m["created_by_name"] == "a" for m in allm)

    # A warehouse holding stock cannot be closed.
    r = owner.patch(f"{INV}/warehouses/{wh['PUNE']}", {"is_active": False})
    assert r.status_code == 409 and r.json()["code"] == "warehouse_has_stock"
    _invariants(clean_db)

    # The database itself keeps the ledger append-only and the balances derived.
    eng = create_engine(clean_db)
    for sql in (
        "UPDATE stock_movements SET quantity = 1000 WHERE id = :r",
        "DELETE FROM stock_movements WHERE id = :r",
        "UPDATE stock_balances SET on_hand = 1000",
        "DELETE FROM stock_balances",
        "DELETE FROM warehouses",
    ):
        with pytest.raises(DBAPIError), eng.begin() as c:
            c.execute(text(sql), {"r": receipt_id})
    with pytest.raises(DBAPIError), eng.begin() as c:
        c.execute(
            text(
                """INSERT INTO stock_movements (organization_id, warehouse_id, item_id, kind,
                       quantity, reverses_id, note, created_by)
                   SELECT organization_id, warehouse_id, item_id, 'reversal', 1, id, 'x', created_by
                   FROM stock_movements WHERE id = :r"""
            ),
            {"r": receipt_id},
        )
    _invariants(clean_db)


@pytest.mark.db
def test_concurrent_issues_cannot_oversell(new_client: Callable[[], Client], clean_db: str) -> None:
    s = _setup(new_client)
    owner, wh, iid = s["owner"], s["wh"], s["item"]["id"]
    assert (
        _move(
            owner, warehouse_id=wh["PUNE"], item_id=iid, kind="receipt", quantity="100"
        ).status_code
        == 201
    )
    eng = create_engine(clean_db)
    with eng.connect() as c:
        org, user = c.execute(
            text("SELECT organization_id, created_by FROM stock_movements LIMIT 1")
        ).one()
    ins = text(
        """INSERT INTO stock_movements (organization_id, warehouse_id, item_id, kind, quantity,
               created_by) VALUES (:o, :w, :i, 'issue', -60, :u)"""
    )
    args = {"o": org, "w": wh["PUNE"], "i": iid, "u": user}
    outcome: dict[str, object] = {}
    first = eng.connect()
    tx = first.begin()
    first.execute(ins, args)  # holds the balance row lock

    def second() -> None:
        try:
            with eng.begin() as c:
                c.execute(ins, args)
            outcome["second"] = "posted"
        except DBAPIError as e:
            outcome["second"] = type(e.orig).__name__

    t = threading.Thread(target=second)
    t.start()
    t.join(0.5)
    assert t.is_alive()  # waiting for the first transaction
    tx.commit()
    first.close()
    t.join(10)
    assert outcome["second"] == "CheckViolation"
    assert _on_hand(owner, iid)["PUNE"] == "40.000"
    _invariants(clean_db)


@pytest.mark.db
def test_inventory_roles_and_tenancy(new_client: Callable[[], Client], clean_db: str) -> None:
    s = _setup(new_client)
    owner, wh, iid = s["owner"], s["wh"], s["item"]["id"]
    viewer = join(new_client, invite(owner, "v@example.com", "viewer"), "Vee")
    store = join(new_client, invite(owner, "w@example.com", "warehouse"), "Wes")
    assert viewer.get(f"{INV}/items").status_code == 200
    assert (
        _move(
            viewer, warehouse_id=wh["PUNE"], item_id=iid, kind="receipt", quantity="1"
        ).status_code
        == 403
    )
    assert viewer.post(f"{INV}/warehouses", {"code": "X", "name": "x"}).status_code == 403
    r = _move(store, warehouse_id=wh["PUNE"], item_id=iid, kind="receipt", quantity="3")
    assert r.status_code == 201 and r.json()["movements"][0]["created_by_name"] == "Wes"

    other = signup(new_client, "b@example.com", "Org B")
    assert other.get(f"{INV}/items/{iid}").status_code == 404
    assert other.get(f"{INV}/items").json() == []
    assert other.get(f"{INV}/movements").json()["items"] == []
    r = _move(other, warehouse_id=wh["PUNE"], item_id=iid, kind="issue", quantity="1")
    assert r.status_code == 404
    mid = r.json() and owner.get(f"{INV}/movements").json()["items"][0]["id"]
    assert other.post(f"{INV}/movements/{mid}/reverse", {"note": "nope"}).status_code == 404
    assert other.patch(f"{INV}/warehouses/{wh['PUNE']}", {"name": "mine"}).status_code == 404
    # Org A's own draft product is private, so Org B cannot stock it.
    r = other.post(f"{INV}/items", {"product_id": s["product"], "sku": "X"})
    assert r.status_code == 422 and r.json()["code"] == "product_not_found"
    # Same codes are fine in another company.
    assert other.post(f"{INV}/warehouses", {"code": "PUNE", "name": "B store"}).status_code == 201
    assert _on_hand(owner, iid)["total"] == str(Decimal("3.000"))
