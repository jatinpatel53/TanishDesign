"""Leads: tenant isolation, roles, duplicates, the pipeline, follow-ups, conversion into a
customer, site and project, CSV import and export, the public enquiry form, and audit."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup
from tests.conftest import TEST_DATABASE_URL

pytestmark = pytest.mark.db
U = "/api/v1/leads"
P = "/api/v1/public/lead-forms"
AUDIT = "/api/v1/organization/audit-events"


def _new(cl: Client, name: str, **extra: object) -> dict:
    r = cl.post(U, {"name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _user_id(cl: Client, email: str) -> str:
    members = cl.get("/api/v1/organization/members").json()
    return next(m["user_id"] for m in members if m["email"] == email)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def test_create_read_and_validation(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    lead = _new(
        a,
        "  Ravi Sharma ",
        phone="+91 98765 43210",
        email="ravi@example.com",
        city="Pune",
        customer_type="residential",
        source="referral",
        source_detail="Mehta family",
        capacity_kwp="5",
        monthly_bill="4,500".replace(",", ""),
        estimated_value="275000",
        roof_type="rcc_flat",
        system_type="grid_tied",
        priority="hot",
    )
    assert lead["name"] == "Ravi Sharma"
    assert lead["code"] == "LD-0001" and lead["stage"] == "new"
    assert lead["capacity_kwp"] == "5" and lead["monthly_bill"] == "4500"
    assert lead["assigned_to"] is None
    assert [x["kind"] for x in lead["activities"]] == ["created"]
    assert _new(a, "Second")["code"] == "LD-0002"
    assert a.get(f"{U}/{lead['id']}").json()["source_detail"] == "Mehta family"

    assert a.post(U, {"name": "  "}).status_code == 422
    assert a.post(U, {"name": "X", "email": "nope"}).status_code == 422
    assert a.post(U, {"name": "X", "capacity_kwp": "0"}).status_code == 422
    assert a.post(U, {"name": "X", "estimated_value": "-1"}).status_code == 422
    assert a.post(U, {"name": "X", "stage": "won"}).status_code == 422
    assert a.post(U, {"name": "X", "organization_id": "x"}).status_code == 422
    assert a.post(U, {"name": "X", "next_follow_up_at": "2030-01-01T10:00:00"}).status_code == 422
    assert a.patch(f"{U}/{lead['id']}", {"name": None}).status_code == 422


def test_tenant_isolation(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    lead = _new(a, "Private Lead", phone="9876543210")
    lid = lead["id"]
    assert b.get(f"{U}/{lid}").status_code == 404
    assert b.patch(f"{U}/{lid}", {"name": "Hijack"}).status_code == 404
    assert b.post(f"{U}/{lid}/stage", {"stage": "contacted"}).status_code == 404
    assert b.post(f"{U}/{lid}/activities", {"kind": "note", "body": "x"}).status_code == 404
    assert b.post(f"{U}/{lid}/convert", {}).status_code == 404
    assert b.delete(f"{U}/{lid}").status_code == 404
    assert b.get(U).json()["total"] == 0
    assert all(c["count"] == 0 for c in b.get(f"{U}/board").json()["columns"])
    assert b.get(f"{U}/summary").json()["open"] == 0
    assert "Private Lead" not in b.get(f"{U}/export.csv").text
    # B's lead with the same phone is not a duplicate of A's.
    _new(b, "Same Phone", phone="9876543210")
    # A cannot assign to B's user, nor convert into B's customer.
    b_user = _user_id(b, "b@example.com")
    r = a.patch(f"{U}/{lid}", {"assigned_to": b_user})
    assert r.status_code == 422 and r.json()["code"] == "invalid_assignee"
    bc = b.post("/api/v1/customers", {"name": "B Customer"}).json()
    assert a.post(f"{U}/{lid}/convert", {"customer_id": bc["id"]}).status_code == 404
    # The enquiry form settings are per organization.
    assert a.put(f"{U}/capture", {"enabled": True}).status_code == 200
    assert b.get(f"{U}/capture").json()["enabled"] is False
    r = a.put(f"{U}/capture", {"enabled": True, "assign_to": b_user})
    assert r.status_code == 422


def test_roles(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    sales = join(new_client, invite(a, "s@example.com", "sales"), "Sales")
    viewer = join(new_client, invite(a, "v@example.com", "viewer"), "Viewer")
    proc = join(new_client, invite(a, "p@example.com", "procurement"), "Proc")
    lead = _new(sales, "From Sales")
    assert viewer.get(f"{U}/{lead['id']}").status_code == 200
    assert viewer.get(U).status_code == 200
    assert viewer.post(U, {"name": "No"}).status_code == 403
    assert viewer.get(f"{U}/export.csv").status_code == 403
    assert proc.patch(f"{U}/{lead['id']}", {"name": "No"}).status_code == 403
    assert (
        proc.post(f"{U}/{lead['id']}/activities", {"kind": "note", "body": "x"}).status_code == 403
    )
    assert sales.delete(f"{U}/{lead['id']}").status_code == 403
    assert sales.put(f"{U}/capture", {"enabled": True}).status_code == 403
    assert sales.get(f"{U}/capture").status_code == 200
    assert a.delete(f"{U}/{lead['id']}").status_code == 204
    assert a.get(f"{U}/{lead['id']}").status_code == 404


def test_duplicates_and_force(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    first = _new(a, "Ravi", phone="+91 98765 43210", email="ravi@example.com")
    r = a.post(U, {"name": "Ravi again", "phone": "098765-43210"})
    assert r.status_code == 409 and r.json()["code"] == "duplicate_lead"
    assert r.json()["details"]["existing_lead_code"] == "LD-0001"
    r = a.post(U, {"name": "By email", "email": "RAVI@example.com"})
    assert r.status_code == 409
    assert (
        a.c.post(
            f"{U}?force=true", json={"name": "Forced", "phone": "9876543210"}, headers=a._h()
        ).status_code
        == 201
    )
    other = _new(a, "Other", phone="9123456780")
    r = a.patch(f"{U}/{other['id']}", {"phone": "98765 43210"})
    assert r.status_code == 409
    # A lost lead is not a duplicate.
    a.post(f"{U}/{first['id']}/stage", {"stage": "lost", "lost_reason": "Budget"})
    r = a.post(U, {"name": "Ravi returns", "email": "ravi@example.com"})
    assert r.status_code == 201


def test_pipeline_follow_ups_board_and_summary(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    sales = join(new_client, invite(a, "s@example.com", "sales"), "Sam Sales")
    sid = _user_id(a, "s@example.com")
    lead = _new(a, "Ravi", estimated_value="300000", capacity_kwp="5")
    lid = lead["id"]

    r = a.patch(f"{U}/{lid}", {"assigned_to": sid})
    assert r.status_code == 200 and r.json()["assigned_to"]["name"] == "Sam Sales"
    assert [x["id"] for x in sales.get(f"{U}?assigned=me").json()["items"]] == [lid]
    assert a.get(f"{U}?assigned=unassigned").json()["total"] == 0

    past = datetime.now(UTC) - timedelta(hours=2)
    r = sales.post(
        f"{U}/{lid}/activities",
        {"kind": "call", "body": "Interested, wants a site visit", "next_follow_up_at": _iso(past)},
    )
    assert r.status_code == 201, r.text
    got = r.json()
    assert got["stage"] == "contacted" and got["last_contacted_at"] is not None
    kinds = [x["kind"] for x in got["activities"]]
    assert {"call", "stage_changed", "follow_up_set", "assigned", "created"} <= set(kinds)
    assert [x["id"] for x in a.get(f"{U}?due=overdue").json()["items"]] == [lid]
    assert [x["id"] for x in a.get(f"{U}?due=today").json()["items"]] == [lid]
    summary = a.get(f"{U}/summary").json()
    assert summary["open"] == 1 and summary["overdue"] == 1 and summary["open_value"] == "300000"
    assert a.get("/api/v1/organization/summary").json()["lead_follow_ups_due"] == 1

    # A note does not count as contact; a null follow-up clears it.
    r = a.post(f"{U}/{lid}/activities", {"kind": "note", "body": "x", "next_follow_up_at": None})
    assert r.json()["next_follow_up_at"] is None
    assert a.get(f"{U}?due=none").json()["total"] == 1

    r = a.post(f"{U}/{lid}/stage", {"stage": "site_visit"})
    assert r.json()["stage"] == "site_visit"
    cols = {c["stage"]: c for c in a.get(f"{U}/board").json()["columns"]}
    assert list(cols) == ["new", "contacted", "site_visit", "proposal", "negotiation"]
    assert cols["site_visit"]["count"] == 1 and cols["site_visit"]["value"] == "300000"

    r = a.post(f"{U}/{lid}/stage", {"stage": "lost"})
    assert r.status_code == 422 and r.json()["code"] == "lost_reason_required"
    later = datetime.now(UTC) + timedelta(days=1)
    a.patch(f"{U}/{lid}", {"next_follow_up_at": _iso(later)})
    r = a.post(f"{U}/{lid}/stage", {"stage": "lost", "lost_reason": "Chose a cheaper installer"})
    got = r.json()
    assert got["stage"] == "lost" and got["closed_at"] and got["next_follow_up_at"] is None
    assert got["lost_reason"] == "Chose a cheaper installer"
    r = a.post(
        f"{U}/{lid}/activities", {"kind": "note", "body": "x", "next_follow_up_at": _iso(later)}
    )
    assert r.status_code == 409 and r.json()["code"] == "lead_closed"
    assert a.get(U).json()["total"] == 0
    assert a.get(f"{U}?stage=lost").json()["total"] == 1

    won = _new(a, "Winner")
    a.post(f"{U}/{won['id']}/stage", {"stage": "won"})
    s = a.get(f"{U}/summary").json()
    assert (s["won_90d"], s["lost_90d"], s["win_rate_pct"]) == (1, 1, "50")
    assert {x["stage"]: x["count"] for x in s["stages"]}["lost"] == 1

    # Reopening clears the close.
    got = a.post(f"{U}/{lid}/stage", {"stage": "negotiation"}).json()
    assert got["closed_at"] is None and got["lost_reason"] is None

    # Search by name, phone digits and number.
    _new(a, "Phone Person", phone="+91 99887 76655")
    assert a.get(f"{U}?q=887766&stage=all").json()["total"] == 1
    assert a.get(f"{U}?q=LD-0002&stage=all").json()["items"][0]["name"] == "Winner"


def test_convert(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    lead = _new(
        a,
        "Ravi Sharma",
        company="Sharma Textiles",
        phone="9876543210",
        email="ravi@example.com",
        address="Plot 4, MIDC",
        city="Pune",
        region="Maharashtra",
        customer_type="industrial",
        capacity_kwp="50",
        monthly_consumption_kwh="6000",
        roof_type="metal_sheet",
        system_type="grid_tied",
        requirement="Wants net metering",
    )
    r = a.post(f"{U}/{lead['id']}/convert", {})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["stage"] == "won" and got["converted_at"]
    assert got["customer"]["label"] == "Sharma Textiles"
    assert got["site"]["label"] == "Sharma Textiles, Pune"
    assert got["project"]["label"].startswith("PRJ-0001")
    customer = a.get(f"/api/v1/customers/{got['customer']['id']}").json()
    assert customer["customer_type"] == "industrial" and customer["city"] == "Pune"
    assert [(k["name"], k["is_primary"]) for k in customer["contacts"]] == [("Ravi Sharma", True)]
    site = a.get(f"/api/v1/sites/{got['site']['id']}").json()
    assert site["monthly_consumption_kwh"] == "6000" and site["roof_type"] == "metal_sheet"
    project = a.get(f"/api/v1/projects/{got['project']['id']}").json()
    assert project["capacity_kwp"] == "50" and project["notes"] == "Wants net metering"

    assert a.post(f"{U}/{lead['id']}/convert", {}).json()["code"] == "already_converted"
    assert a.delete(f"{U}/{lead['id']}").json()["code"] == "lead_converted"
    assert a.post(f"{U}/{lead['id']}/stage", {"stage": "negotiation"}).status_code == 409

    # Same email as an existing customer: offer that customer, or force a new one.
    second = _new(a, "Ravi again", email="ravi@example.com", city="Nashik")
    r = a.post(f"{U}/{second['id']}/convert", {})
    assert r.status_code == 409 and r.json()["code"] == "duplicate_customer"
    cid = r.json()["details"]["existing_customer_id"]
    r = a.post(f"{U}/{second['id']}/convert", {"customer_id": cid, "create_project": False})
    assert r.status_code == 200
    assert r.json()["customer"]["id"] == cid and r.json()["project"] is None
    assert len(a.get(f"/api/v1/sites?customer_id={cid}").json()["items"]) == 2

    lost = _new(a, "Lost one")
    a.post(f"{U}/{lost['id']}/stage", {"stage": "lost", "lost_reason": "No roof"})
    assert a.post(f"{U}/{lost['id']}/convert", {}).json()["code"] == "lead_lost"


def test_import_and_export(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    _new(a, "Existing", phone="9000000001")
    csv_text = (
        "﻿Full Name,Mobile,E-mail,City,State,Pincode,Electricity Bill,Lead Source,Remarks\n"
        'Asha,9000000002,asha@example.com,Surat,Gujarat,395001,"3,200",Social Media,Roof ready\n'
        "Bad Email,9000000003,not-an-email,Surat,,,,,\n"
        "Dup Of Existing,+91 90000 00001,,,,,,,\n"
        "Dup In File,9000000002,,,,,,,\n"
        ",9000000004,,,,,,,\n"
        "\n"
        "Kiran,,kiran@example.com,Vadodara,,,,,\n"
    )
    r = a.post(f"{U}/import", {"csv": csv_text, "dry_run": True, "source": "advertisement"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["rows"], out["valid"], out["created"], out["duplicates"]) == (6, 2, 0, 2)
    assert [e["row"] for e in out["errors"]] == [3, 6]
    assert "phone" in out["columns"] and "monthly_bill" in out["columns"]
    assert a.get(f"{U}?stage=all").json()["total"] == 1

    r = a.post(f"{U}/import", {"csv": csv_text, "dry_run": False, "source": "advertisement"})
    assert r.json()["created"] == 2
    items = {x["name"]: x for x in a.get(f"{U}?stage=all").json()["items"]}
    assert items["Asha"]["source"] == "social_media" and items["Kiran"]["source"] == "advertisement"
    asha = a.get(f"{U}/{items['Asha']['id']}").json()
    assert asha["monthly_bill"] == "3200" and asha["region"] == "Gujarat"
    assert asha["requirement"] == "Roof ready"

    assert (
        a.post(f"{U}/import", {"csv": "phone,city\n1,2\n"}).json()["code"] == "missing_name_column"
    )

    body = a.get(f"{U}/export.csv?stage=all").text
    assert body.startswith("﻿lead,name") and "Asha" in body and "LD-0003" in body


def test_public_enquiry_form(
    new_client: Callable[[], Client], monkeypatch: pytest.MonkeyPatch
) -> None:
    a = signup(new_client, "a@example.com", "Sunrise Solar")
    sales = join(new_client, invite(a, "s@example.com", "sales"), "Sam")
    sid = _user_id(a, "s@example.com")
    visitor = new_client()

    assert a.get(f"{U}/capture").json() == {
        "enabled": False,
        "form_key": "",
        "path": "",
        "intro": None,
        "assign_to": None,
    }
    assert a.post(f"{U}/capture/rotate").status_code == 404
    cap = a.put(
        f"{U}/capture", {"enabled": True, "intro": "Free site survey", "assign_to": sid}
    ).json()
    key = cap["form_key"]
    assert cap["path"] == f"/enquire/{key}" and cap["assign_to"]["name"] == "Sam"

    form = visitor.get(f"{P}/{key}").json()
    assert form == {"organization_name": "Sunrise Solar", "intro": "Free site survey"}
    assert visitor.get(f"{P}/not-a-real-key-123456").status_code == 404
    assert visitor.get(f"{P}/bad").status_code == 404

    monkeypatch.setattr("app.leads.public.client_ip", lambda _r: "203.0.113.9")
    enquiry = {
        "name": "Meena",
        "phone": "+91 91234 56789",
        "city": "Indore",
        "monthly_bill": "2500",
        "message": "3 kW for my home",
    }
    r = visitor.post(f"{P}/{key}", enquiry)
    assert r.status_code == 202 and r.json() == {"status": "received"}
    leads = sales.get(f"{U}?assigned=me").json()["items"]
    assert [(x["name"], x["source"]) for x in leads] == [("Meena", "web_form")]
    lead = a.get(f"{U}/{leads[0]['id']}").json()
    assert lead["requirement"] == "3 kW for my home" and lead["monthly_bill"] == "2500"

    # The same phone again adds to the open lead instead of making a new one.
    r = visitor.post(f"{P}/{key}", {**enquiry, "phone": "09123456789", "message": "Any update?"})
    assert r.status_code == 202
    assert a.get(U).json()["total"] == 1
    acts = a.get(f"{U}/{lead['id']}").json()["activities"]
    assert acts[0]["kind"] == "enquired_again" and acts[0]["body"] == "Any update?"

    # Honeypot: accepted, dropped.
    r = visitor.post(
        f"{P}/{key}", {"name": "Bot", "phone": "9999999999", "website": "spam.example"}
    )
    assert r.status_code == 202 and a.get(U).json()["total"] == 1

    assert visitor.post(f"{P}/{key}", {"name": "No phone"}).status_code == 422
    for i in range(4):
        assert (
            visitor.post(f"{P}/{key}", {"name": f"P{i}", "phone": f"970000000{i}"}).status_code
            == 202
        )
    r = visitor.post(f"{P}/{key}", {"name": "Sixth", "phone": "9800000000"})
    assert r.status_code == 429 and r.json()["code"] == "too_many_enquiries"

    new_key = a.post(f"{U}/capture/rotate").json()["form_key"]
    assert new_key != key
    assert visitor.get(f"{P}/{key}").status_code == 404
    assert visitor.get(f"{P}/{new_key}").status_code == 200
    a.put(f"{U}/capture", {"enabled": False})
    assert visitor.get(f"{P}/{new_key}").status_code == 404
    assert visitor.post(f"{P}/{new_key}", enquiry).status_code == 404


def test_audit_and_activity_guard(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    lead = _new(a, "Ravi", phone="9876543210", email="ravi@example.com")
    a.post(f"{U}/{lead['id']}/activities", {"kind": "call", "body": "Spoke"})
    a.patch(f"{U}/{lead['id']}", {"city": "Pune"})
    a.get(f"{U}/export.csv")
    events = a.c.get(AUDIT).json()["items"]
    acts = {e["action"] for e in events}
    assert {"lead.created", "lead.activity_logged", "lead.updated", "leads.exported"} <= acts
    lead_events = [e for e in events if e["action"].startswith("lead")]
    assert "9876543210" not in str(lead_events) and "ravi@example.com" not in str(lead_events)
    assert next(e for e in events if e["action"] == "lead.updated")["metadata"] == {
        "fields": ["city"]
    }

    eng = create_engine(TEST_DATABASE_URL)
    try:
        with pytest.raises(DBAPIError, match="lead activities never change"), eng.begin() as c:
            c.execute(text("UPDATE lead_activities SET body = 'edited'"))
        with pytest.raises(DBAPIError, match="ck_leads_lost_reason"), eng.begin() as c:
            c.execute(text("UPDATE leads SET stage = 'lost', closed_at = now()"))
    finally:
        eng.dispose()
