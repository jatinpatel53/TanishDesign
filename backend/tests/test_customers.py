"""Customers and contacts: tenant isolation, roles, duplicates, primary contact, search,
paging, archive, CSV export and audit."""

from collections.abc import Callable

import pytest

from tests.clients import Client, invite, join, signup

U = "/api/v1/customers"


def _new(cl: Client, name: str, **extra: object) -> dict:
    r = cl.post(U, {"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.db
def test_create_with_primary_contact_and_read(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    c = _new(
        a,
        "  Sharma Residence ",
        customer_type="residential",
        email="ravi@example.com",
        phone="+91 98765 43210",
        gstin="27abcde1234f1z5",
        city="Pune",
        region="Maharashtra",
        primary_contact={"name": "Ravi Sharma", "designation": "Owner"},
    )
    assert c["name"] == "Sharma Residence"
    assert c["gstin"] == "27ABCDE1234F1Z5"
    assert c["country_code"] == "IN" and c["status"] == "active"
    assert [(k["name"], k["is_primary"]) for k in c["contacts"]] == [("Ravi Sharma", True)]
    got = a.get(f"{U}/{c['id']}").json()
    assert got["contacts"][0]["designation"] == "Owner"


@pytest.mark.db
def test_validation(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    assert a.post(U, {"name": "   "}).status_code == 422
    assert a.post(U, {"name": "X", "email": "not-an-email"}).status_code == 422
    assert a.post(U, {"name": "X", "gstin": "123"}).status_code == 422
    assert a.post(U, {"name": "X", "customer_type": "alien"}).status_code == 422
    assert a.post(U, {"name": "X", "organization_id": "x"}).status_code == 422
    c = _new(a, "Y", email="  ")
    assert c["email"] is None


@pytest.mark.db
def test_tenant_isolation(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    c = _new(a, "Private Customer")
    assert b.get(f"{U}/{c['id']}").status_code == 404
    assert b.patch(f"{U}/{c['id']}", {"name": "Hijack"}).status_code == 404
    assert b.post(f"{U}/{c['id']}/contacts", {"name": "Spy"}).status_code == 404
    assert b.get(U).json()["items"] == []
    assert "Private Customer" not in b.get(f"{U}/export.csv").text


@pytest.mark.db
def test_roles(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    sales = join(new_client, invite(a, "s@example.com", "sales"), "Sales")
    viewer = join(new_client, invite(a, "v@example.com", "viewer"), "Viewer")
    proc = join(new_client, invite(a, "p@example.com", "procurement"), "Proc")
    c = _new(sales, "From Sales")
    assert viewer.get(f"{U}/{c['id']}").status_code == 200
    assert viewer.post(U, {"name": "No"}).status_code == 403
    assert proc.patch(f"{U}/{c['id']}", {"name": "No"}).status_code == 403
    assert viewer.get(f"{U}/export.csv").status_code == 403


@pytest.mark.db
def test_duplicates_and_force(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    first = _new(a, "First", email="same@example.com")
    r = a.post(U, {"name": "Second", "email": "SAME@example.com"})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "duplicate_customer"
    assert body["details"]["existing_customer_id"] == first["id"]
    assert (
        a.post(f"{U}?force=true", {"name": "Second", "email": "same@example.com"}).status_code
        == 201
    )
    other = _new(a, "Third")
    r = a.patch(f"{U}/{other['id']}", {"email": "same@example.com"})
    assert r.status_code == 409
    # another organization may hold the same email
    b = signup(new_client, "b@example.com", "Org B")
    assert b.post(U, {"name": "B's", "email": "same@example.com"}).status_code == 201


@pytest.mark.db
def test_contacts_primary_rules(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    c = _new(a, "Factory Ltd", customer_type="industrial")
    k1 = a.post(f"{U}/{c['id']}/contacts", {"name": "Asha"}).json()
    assert k1["is_primary"] is True  # first contact becomes primary
    k2 = a.post(f"{U}/{c['id']}/contacts", {"name": "Bala", "email": "b@x.in"}).json()
    assert k2["is_primary"] is False
    r = a.patch(f"{U}/{c['id']}/contacts/{k2['id']}", {"is_primary": True})
    assert r.status_code == 200 and r.json()["is_primary"] is True
    prim = [k["name"] for k in a.get(f"{U}/{c['id']}").json()["contacts"] if k["is_primary"]]
    assert prim == ["Bala"]
    assert a.delete(f"{U}/{c['id']}/contacts/{k2['id']}").status_code == 204
    left = a.get(f"{U}/{c['id']}").json()["contacts"]
    assert [(k["name"], k["is_primary"]) for k in left] == [("Asha", True)]
    other = _new(a, "Other")
    assert a.delete(f"{U}/{other['id']}/contacts/{k1['id']}").status_code == 404


@pytest.mark.db
def test_search_paging_and_archive(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    for i in range(7):
        _new(a, f"Customer {i:02d}", city="Nagpur" if i % 2 else "Indore")
    c = _new(a, "Zed School", customer_type="institutional")
    a.post(f"{U}/{c['id']}/contacts", {"name": "Principal Kumar", "phone": "+91 22 1234 5678"})
    assert [x["name"] for x in a.get(f"{U}?q=kumar").json()["items"]] == ["Zed School"]
    assert len(a.get(f"{U}?q=nagpur").json()["items"]) == 3
    p1 = a.get(f"{U}?limit=5").json()
    assert len(p1["items"]) == 5 and p1["next_cursor"]
    p2 = a.get(f"{U}?limit=5&cursor={p1['next_cursor']}").json()
    assert len(p2["items"]) == 3 and p2["next_cursor"] is None
    names = [x["name"] for x in p1["items"] + p2["items"]]
    assert names == sorted(names, key=str.lower)
    assert p2["items"][-1]["primary_contact"] == "Principal Kumar"
    assert a.get(f"{U}?cursor=garbage").status_code == 422

    r = a.patch(f"{U}/{c['id']}", {"status": "archived"})
    assert r.status_code == 200 and r.json()["status"] == "archived"
    assert "Zed School" not in [x["name"] for x in a.get(U).json()["items"]]
    assert [x["name"] for x in a.get(f"{U}?state=archived").json()["items"]] == ["Zed School"]
    assert a.patch(f"{U}/{c['id']}", {"status": None}).status_code == 422
    assert a.get("/api/v1/organization/summary").json()["customers"] == 7


@pytest.mark.db
def test_export_csv_and_audit(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _new(a, '=HYPERLINK("http://x")', email="h@example.com")
    _new(a, "Normal Co", primary_contact={"name": "Neha"})
    r = a.get(f"{U}/export.csv")
    assert r.status_code == 200
    text = r.content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("name,customer_type,primary_contact")
    assert "'=HYPERLINK" in text and "Neha" in text
    actions = [
        e["action"] for e in a.get("/api/v1/organization/audit-events?limit=200").json()["items"]
    ]
    assert "customers.exported" in actions and "customer.created" in actions
    created = next(
        e
        for e in a.get("/api/v1/organization/audit-events?limit=200").json()["items"]
        if e["action"] == "customer.created"
    )
    assert "h@example.com" not in str(created)
