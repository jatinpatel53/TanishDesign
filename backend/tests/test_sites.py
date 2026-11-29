"""Sites: belong to one customer of the same organization; exact decimals; location rules;
roles; search; archive."""

from collections.abc import Callable

import pytest

from tests.clients import Client, invite, join, signup

C = "/api/v1/customers"
S = "/api/v1/sites"


def _customer(cl: Client, name: str = "Sharma Residence") -> dict:
    r = cl.post(C, {"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _site(cl: Client, cid: str, name: str, **extra: object) -> dict:
    r = cl.post(f"{C}/{cid}/sites", {"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.db
def test_create_with_survey_details(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    c = _customer(a)
    s = _site(
        a,
        c["id"],
        "Home rooftop",
        address_line1="12 MG Road",
        city="Pune",
        region="Maharashtra",
        postal_code="411001",
        latitude="18.520430123",
        longitude=73.856743,
        utility_name="MSEDCL",
        grid_connection_type="lt",
        supply_phase="three",
        sanctioned_load_kw="7.5",
        consumer_number="170012345678",
        tariff_category="LT-I Residential",
        monthly_consumption_kwh="420",
        roof_type="rcc_flat",
        roof_area_m2="85.555",
        building_height_m="9",
    )
    assert s["customer_name"] == "Sharma Residence"
    assert s["latitude"] == "18.52043" and s["longitude"] == "73.856743"
    assert s["sanctioned_load_kw"] == "7.5" and s["roof_area_m2"] == "85.56"
    assert s["timezone"] == "Asia/Kolkata" and s["country_code"] == "IN"
    assert a.get(f"{S}/{s['id']}").json()["roof_type"] == "rcc_flat"


@pytest.mark.db
def test_validation_and_location_pairs(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    c = _customer(a)
    base = f"{C}/{c['id']}/sites"
    assert a.post(base, {"name": "X", "latitude": "95", "longitude": "70"}).status_code == 422
    assert a.post(base, {"name": "X", "latitude": "18.5"}).status_code == 422
    assert a.post(base, {"name": "X", "roof_type": "straw"}).status_code == 422
    assert a.post(base, {"name": "X", "sanctioned_load_kw": "-1"}).status_code == 422
    assert a.post(base, {"name": "X", "sanctioned_load_kw": "abc"}).status_code == 422
    assert a.post(base, {"name": "X", "grid_connection_type": "mv"}).status_code == 422
    s = _site(a, c["id"], "Ok", latitude="", longitude="", roof_type="")
    assert s["latitude"] is None and s["roof_type"] is None
    r = a.patch(f"{S}/{s['id']}", {"latitude": "18.5"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_location"
    r = a.patch(f"{S}/{s['id']}", {"latitude": "18.5", "longitude": "73.8"})
    assert r.status_code == 200 and r.json()["longitude"] == "73.8"


@pytest.mark.db
def test_isolation_and_roles(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    c = _customer(a)
    s = _site(a, c["id"], "Factory roof")
    assert b.get(f"{S}/{s['id']}").status_code == 404
    assert b.patch(f"{S}/{s['id']}", {"name": "x"}).status_code == 404
    assert b.post(f"{C}/{c['id']}/sites", {"name": "Sneaky"}).status_code == 404
    assert b.get(S).json()["items"] == []
    viewer = join(new_client, invite(a, "v@example.com", "viewer"), "Viewer")
    eng = join(new_client, invite(a, "e@example.com", "engineer"), "Eng")
    assert viewer.get(f"{S}/{s['id']}").status_code == 200
    assert viewer.post(f"{C}/{c['id']}/sites", {"name": "No"}).status_code == 403
    assert viewer.patch(f"{S}/{s['id']}", {"name": "No"}).status_code == 403
    assert eng.patch(f"{S}/{s['id']}", {"roof_area_m2": "120"}).status_code == 200


@pytest.mark.db
def test_search_filter_archive(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    c1 = _customer(a, "Kulkarni Family")
    c2 = _customer(a, "Sunrise Textiles")
    _site(a, c1["id"], "Home", city="Nashik")
    _site(a, c2["id"], "Plant 1", city="Pune", consumer_number="HT-9988")
    p2 = _site(a, c2["id"], "Plant 2", city="Pune")
    assert len(a.get(f"{S}?customer_id={c2['id']}").json()["items"]) == 2
    assert [x["name"] for x in a.get(f"{S}?q=kulkarni").json()["items"]] == ["Home"]
    assert [x["name"] for x in a.get(f"{S}?q=9988").json()["items"]] == ["Plant 1"]
    page = a.get(f"{S}?limit=2").json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    rest = a.get(f"{S}?limit=2&cursor={page['next_cursor']}").json()
    assert [x["name"] for x in page["items"] + rest["items"]] == ["Home", "Plant 1", "Plant 2"]
    assert a.patch(f"{S}/{p2['id']}", {"status": "archived"}).json()["status"] == "archived"
    assert len(a.get(f"{S}?customer_id={c2['id']}").json()["items"]) == 1
    assert a.get("/api/v1/organization/summary").json()["sites"] == 2
    assert a.patch(f"{C}/{c1['id']}", {"status": "archived"}).status_code == 200
    r = a.post(f"{C}/{c1['id']}/sites", {"name": "New"})
    assert r.status_code == 409 and r.json()["code"] == "customer_archived"
    events = a.get("/api/v1/organization/audit-events?limit=200").json()["items"]
    actions = {e["action"] for e in events}
    assert {"site.created", "site.archived"} <= actions
