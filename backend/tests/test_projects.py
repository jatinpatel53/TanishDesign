"""Projects: numbering, the start-from-site rule, the estimate, autosave with optimistic
locking, the draft -> review -> release workflow, immutability, roles and isolation."""

from collections.abc import Callable

import pytest
from sqlalchemy import create_engine, text

from tests.clients import Client, invite, join, signup

C = "/api/v1/customers"
P = "/api/v1/projects"


def _site(cl: Client, cname: str = "Sharma Residence", sname: str = "Home roof", **extra: object):
    c = cl.post(C, {"name": cname}).json()
    r = cl.post(f"{C}/{c['id']}/sites", {"name": sname, **extra})
    assert r.status_code == 201, r.text
    return c, r.json()


def _project(cl: Client, site_id: str, **extra: object) -> dict:
    r = cl.post(P, {"site_id": site_id, **extra})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.db
def test_create_numbering_defaults_and_estimate(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    c, s = _site(a, monthly_consumption_kwh="600")
    p = _project(
        a,
        s["id"],
        assumptions={"capacity_kwp": "5", "capex_per_kwp": "50000", "tariff_per_kwh": "8"},
    )
    assert p["code"] == "PRJ-0001" and p["name"] == "Home roof 5 kWp"
    assert p["customer_id"] == c["id"] and p["status"] == "draft"
    assert p["capacity_kwp"] == "5" and p["currency_code"] == "INR"
    rev = p["current_revision"]
    assert rev["revision_number"] == 1 and rev["status"] == "draft" and rev["editable"]
    a_ = rev["assumptions"]
    assert a_["tilt_deg"] == "15" and a_["dc_ac_ratio"] == "1.2" and a_["system_losses_pct"] == "14"
    est = rev["estimate"]
    # 5 kWp x 1650 x 0.86 = 7095 kWh a year
    assert est["annual_generation_kwh"] == "7095" and est["monthly_generation_kwh"] == "591"
    assert est["annual_savings"] == "56760" and est["capex_total"] == "250000"
    assert est["inverter_ac_kw"] == "4.17" and est["roof_area_needed_m2"] == "50"
    assert est["consumption_offset_pct"] == "99"
    assert 3 < float(est["simple_payback_years"]) < 5
    p2 = _project(a, s["id"], name="  Phase 2 carport ", system_type="hybrid")
    assert p2["code"] == "PRJ-0002" and p2["name"] == "Phase 2 carport"
    assert p2["current_revision"]["estimate"]["annual_generation_kwh"] is None
    b = signup(new_client, "b@example.com", "Org B")
    _, sb = _site(b)
    assert _project(b, sb["id"])["code"] == "PRJ-0001"


@pytest.mark.db
def test_validation(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _, s = _site(a)
    bad = [
        {"capacity_kwp": "0"},
        {"tilt_deg": "91"},
        {"dc_ac_ratio": "abc"},
        {"system_losses_pct": "-1"},
        {"made_up": "1"},
    ]
    for assumptions in bad:
        r = a.post(P, {"site_id": s["id"], "assumptions": assumptions})
        assert r.status_code == 422, assumptions
    assert a.post(P, {"site_id": s["id"], "system_type": "nuclear"}).status_code == 422
    r = a.post(P, {"site_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404
    p = _project(a, s["id"], assumptions={"capacity_kwp": "3.3337"})
    assert p["current_revision"]["assumptions"]["capacity_kwp"] == "3.334"
    a.patch(f"/api/v1/sites/{s['id']}", {"status": "archived"})
    r = a.post(P, {"site_id": s["id"]})
    assert r.status_code == 409 and r.json()["code"] == "site_archived"


@pytest.mark.db
def test_autosave_conflict_and_workflow(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _, s = _site(a)
    p = _project(a, s["id"])
    url = f"{P}/{p['id']}/revisions/1"
    r = a.post(f"{url}/submit")
    assert r.status_code == 422 and r.json()["code"] == "capacity_required"
    r = a.patch(url, {"lock_version": 1, "assumptions": {"capacity_kwp": "10", "tilt_deg": "12"}})
    assert r.status_code == 200 and r.json()["lock_version"] == 2
    assert a.get(f"{P}/{p['id']}").json()["capacity_kwp"] == "10"
    r = a.patch(url, {"lock_version": 1, "assumptions": {"capacity_kwp": "11"}})
    assert r.status_code == 409 and r.json()["code"] == "revision_conflict"
    assert r.json()["details"]["current_lock_version"] == 2
    # A null clears a field; a missing one takes the default.
    r = a.patch(url, {"lock_version": 2, "assumptions": {"capacity_kwp": "10", "tilt_deg": None}})
    assert r.json()["assumptions"]["tilt_deg"] is None
    assert r.json()["assumptions"]["azimuth_deg"] == "180"
    r = a.post(f"{url}/submit")
    assert r.status_code == 200 and r.json()["status"] == "engineering_review"
    assert not r.json()["editable"]
    assert a.get(f"{P}/{p['id']}").json()["status"] == "active"
    r = a.patch(url, {"lock_version": r.json()["lock_version"], "assumptions": {}})
    assert r.status_code == 409 and r.json()["code"] == "revision_locked"
    assert a.post(f"{url}/return").json()["status"] == "draft"
    a.post(f"{url}/submit")
    r = a.post(f"{url}/release", {"note": "Issued for quotation"})
    assert r.status_code == 200 and r.json()["status"] == "released"
    assert (
        r.json()["released_by_name"] == "a" and r.json()["release_note"] == "Issued for quotation"
    )
    assert a.post(f"{url}/release", {}).json()["code"] == "invalid_revision_state"
    # Revision 2 copies revision 1; only one open revision at a time.
    r2 = a.post(f"{P}/{p['id']}/revisions")
    assert r2.status_code == 201 and r2.json()["revision_number"] == 2
    assert r2.json()["assumptions"]["capacity_kwp"] == "10"
    assert a.post(f"{P}/{p['id']}/revisions").json()["code"] == "open_revision_exists"
    u2 = f"{P}/{p['id']}/revisions/2"
    a.patch(u2, {"lock_version": 1, "assumptions": {"capacity_kwp": "12"}})
    a.post(f"{u2}/submit")
    a.post(f"{u2}/release", {})
    full = a.get(f"{P}/{p['id']}").json()
    assert [(x["revision_number"], x["status"]) for x in full["revisions"]] == [
        (2, "released"),
        (1, "superseded"),
    ]
    assert full["current_revision"]["revision_number"] == 2
    assert a.get(url).json()["assumptions"]["capacity_kwp"] == "10"
    actions = {
        e["action"] for e in a.get("/api/v1/organization/audit-events?limit=200").json()["items"]
    }
    assert {
        "project.created",
        "project.revision_submitted",
        "project.revision_returned",
        "project.revision_released",
        "project.revision_created",
    } <= actions


@pytest.mark.db
def test_released_revision_is_immutable_in_database(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _, s = _site(a)
    p = _project(a, s["id"], assumptions={"capacity_kwp": "4"})
    url = f"{P}/{p['id']}/revisions/1"
    a.post(f"{url}/submit")
    a.post(f"{url}/release", {})
    eng = create_engine(clean_db)
    with pytest.raises(Exception, match="immutable"), eng.begin() as conn:
        conn.execute(text("UPDATE project_revisions SET assumptions = '{}'::jsonb"))
    with pytest.raises(Exception, match="cannot delete"), eng.begin() as conn:
        conn.execute(text("DELETE FROM project_revisions"))
    eng.dispose()


@pytest.mark.db
def test_roles_isolation_search_and_status(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    _, s1 = _site(a, "Kulkarni Family", "Home", city="Nashik")
    _, s2 = _site(a, "Sunrise Textiles", "Plant 1", city="Pune")
    p1 = _project(a, s1["id"], assumptions={"capacity_kwp": "5"})
    p2 = _project(a, s2["id"], assumptions={"capacity_kwp": "150"})
    p3 = _project(a, s2["id"], name="Plant 1 phase 2")
    assert b.get(f"{P}/{p1['id']}").status_code == 404
    assert b.patch(f"{P}/{p1['id']}", {"name": "x"}).status_code == 404
    assert b.post(P, {"site_id": s1["id"]}).status_code == 404
    assert b.get(P).json()["items"] == []
    assert [x["code"] for x in a.get(P).json()["items"]] == ["PRJ-0003", "PRJ-0002", "PRJ-0001"]
    assert [x["name"] for x in a.get(f"{P}?q=kulkarni").json()["items"]] == [p1["name"]]
    assert [x["code"] for x in a.get(f"{P}?q=PRJ-0002").json()["items"]] == ["PRJ-0002"]
    assert len(a.get(f"{P}?site_id={s2['id']}").json()["items"]) == 2
    page = a.get(f"{P}?limit=2").json()
    rest = a.get(f"{P}?limit=2&cursor={page['next_cursor']}").json()
    assert [x["code"] for x in rest["items"]] == ["PRJ-0001"] and rest["next_cursor"] is None
    summary = a.get("/api/v1/organization/summary").json()
    assert summary["projects"] == 3 and summary["pipeline_kwp"] == "155"
    r = a.patch(f"{P}/{p3['id']}", {"status": "lost", "notes": "Went with a competitor"})
    assert r.json()["status"] == "lost" and r.json()["notes"] == "Went with a competitor"
    assert len(a.get(P).json()["items"]) == 2 and len(a.get(f"{P}?state=lost").json()["items"]) == 1
    assert a.patch(f"{P}/{p3['id']}", {"status": None}).status_code == 422
    viewer = join(new_client, invite(a, "v@example.com", "viewer"), "Viewer")
    sales = join(new_client, invite(a, "s@example.com", "sales"), "Sales")
    assert viewer.get(f"{P}/{p2['id']}").status_code == 200
    assert viewer.post(P, {"site_id": s1["id"]}).status_code == 403
    u = f"{P}/{p2['id']}/revisions/1"
    assert viewer.patch(u, {"lock_version": 1, "assumptions": {}}).status_code == 403
    assert sales.post(f"{u}/submit").status_code == 200
    assert sales.post(f"{u}/release", {}).status_code == 403
    assert sales.post(f"{u}/return").status_code == 403
    eng = join(new_client, invite(a, "e@example.com", "engineer"), "Eng")
    assert eng.post(f"{u}/release", {}).json()["status"] == "released"
    assert b.get(u).status_code == 404
