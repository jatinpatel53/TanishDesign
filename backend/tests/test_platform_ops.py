"""Platform owner controls: overview, suspending companies, disabling accounts, signing people out,
the platform-wide activity log, and the create-owner command line."""

import io
from collections.abc import Callable

import pytest
from sqlalchemy import create_engine, text

from app.billing import admin as admin_cli
from app.core.config import get_settings
from tests.clients import PASSWORD, Client, signup
from tests.test_billing import _make_admin

PL = "/api/v1/platform"


def _owner_and_company(new_client: Callable[[], Client], db: str) -> tuple[Client, Client]:
    staff = signup(new_client, "ops@example.com", "Platform Ops")
    _make_admin(db, staff)
    company = signup(new_client, "boss@example.com", "Sunrise EPC")
    return staff, company


def _login(new_client: Callable[[], Client], email: str) -> int:
    r = new_client().post("/api/v1/auth/login", {"email": email, "password": PASSWORD})
    return r.status_code


@pytest.mark.db
def test_platform_controls_are_hidden_from_everyone_else(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    staff, company = _owner_and_company(new_client, clean_db)
    org = company.me()["active_organization_id"]
    uid = staff.me()["user"]["id"]
    assert company.get(f"{PL}/overview").status_code == 404
    assert company.get(f"{PL}/users").status_code == 404
    assert company.get(f"{PL}/activity").status_code == 404
    suspend = {"status": "suspended", "reason": "testing"}
    r = company.patch(f"{PL}/organizations/{org}/status", suspend)
    assert r.status_code == 404
    r = company.patch(f"{PL}/users/{uid}/status", {"status": "disabled", "reason": "nope"})
    assert r.status_code == 404
    assert company.post(f"{PL}/users/{uid}/sign-out").status_code == 404
    # The owner can see everyone.
    assert staff.get(f"{PL}/overview").status_code == 200


@pytest.mark.db
def test_overview_counts(new_client: Callable[[], Client], clean_db: str) -> None:
    staff, _ = _owner_and_company(new_client, clean_db)
    o = staff.get(f"{PL}/overview").json()
    assert o["companies_total"] == 2 and o["companies_active"] == 2
    assert o["companies_new_30d"] == 2
    assert o["users_total"] == 2 and o["users_active"] == 2 and o["users_seen_7d"] == 2
    assert o["subscriptions_paying"] == 0 and o["collected_30d"] == []
    assert {c["name"] for c in o["recent_companies"]} == {"Platform Ops", "Sunrise EPC"}


@pytest.mark.db
def test_suspending_a_company_locks_it_out_until_reactivated(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    staff, company = _owner_and_company(new_client, clean_db)
    org = company.me()["active_organization_id"]
    assert company.get("/api/v1/organization/members").status_code == 200

    r = staff.patch(
        f"{PL}/organizations/{org}/status", {"status": "suspended", "reason": "Unpaid invoice"}
    )
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert company.get("/api/v1/organization/members").status_code == 403
    assert company.me()["memberships"] == []

    r = staff.patch(f"{PL}/organizations/{org}/status", {"status": "active", "reason": "Paid"})
    assert r.status_code == 200
    # The web app loads /auth/me on every page, which points the session back at the company.
    assert company.me()["active_organization_id"] == org
    assert company.get("/api/v1/organization/members").status_code == 200

    acts = staff.get(f"{PL}/activity?action=platform.organization").json()["items"]
    assert [a["action"] for a in acts] == [
        "platform.organization_reactivated",
        "platform.organization_suspended",
    ]
    assert all(a["acting_as_platform"] and a["organization_name"] == "Sunrise EPC" for a in acts)
    assert acts[1]["metadata"] == {"reason": "Unpaid invoice"}
    # The company sees the platform's action in its own activity log too.
    own = company.get("/api/v1/organization/audit-events?action=platform.organization_suspended")
    assert len(own.json()["items"]) == 1

    # A reason is required.
    r = staff.patch(f"{PL}/organizations/{org}/status", {"status": "suspended", "reason": ""})
    assert r.status_code == 422


@pytest.mark.db
def test_disabling_a_user_ends_their_sessions_and_blocks_sign_in(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    staff, company = _owner_and_company(new_client, clean_db)
    uid = company.me()["user"]["id"]
    users = {u["email"]: u for u in staff.get(f"{PL}/users").json()}
    assert users["ops@example.com"]["platform_owner"] is True
    assert users["boss@example.com"]["companies"][0]["role"] == "owner"
    assert staff.get(f"{PL}/users?q=boss").json()[0]["id"] == uid

    r = staff.patch(f"{PL}/users/{uid}/status", {"status": "disabled", "reason": "Abuse report"})
    assert r.status_code == 200 and r.json()["status"] == "disabled"
    assert company.get("/api/v1/auth/me").status_code == 401
    assert _login(new_client, "boss@example.com") == 401
    assert [u["email"] for u in staff.get(f"{PL}/users?status=disabled").json()] == [
        "boss@example.com"
    ]

    r = staff.patch(f"{PL}/users/{uid}/status", {"status": "active", "reason": "Resolved"})
    assert r.status_code == 200
    assert _login(new_client, "boss@example.com") == 200

    # The owner cannot lock themselves out from here.
    me = staff.me()["user"]["id"]
    r = staff.patch(f"{PL}/users/{me}/status", {"status": "disabled", "reason": "oops"})
    assert r.status_code == 409 and r.json()["code"] == "cannot_change_self"


@pytest.mark.db
def test_sign_out_everywhere(new_client: Callable[[], Client], clean_db: str) -> None:
    staff, company = _owner_and_company(new_client, clean_db)
    uid = company.me()["user"]["id"]
    second = new_client()
    second.post("/api/v1/auth/login", {"email": "boss@example.com", "password": PASSWORD})
    r = staff.post(f"{PL}/users/{uid}/sign-out")
    assert r.status_code == 200 and r.json()["sessions_ended"] == 2
    assert company.get("/api/v1/auth/me").status_code == 401
    assert second.get("/api/v1/auth/me").status_code == 401
    assert _login(new_client, "boss@example.com") == 200  # not disabled, just signed out


@pytest.mark.db
def test_activity_pages_through_every_event_once(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    staff, _ = _owner_and_company(new_client, clean_db)
    for i in range(3):
        signup(new_client, f"extra{i}@example.com", f"Extra {i}")
    seen: list[str] = []
    cursor = None
    while True:
        url = f"{PL}/activity?limit=2" + (f"&cursor={cursor}" if cursor else "")
        page = staff.get(url.replace("+", "%2B")).json()
        seen += [e["id"] for e in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    with create_engine(clean_db).connect() as c:
        total = c.execute(text("SELECT count(*) FROM audit_events")).scalar_one()
    assert len(seen) == len(set(seen)) == total
    assert staff.get(f"{PL}/activity?cursor=garbage").status_code == 422


@pytest.mark.db
def test_create_owner_command(
    clean_db: str, new_client: Callable[[], Client], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings().model_copy(update={"platform_owner_email": "owner@tanish.example"})
    monkeypatch.setattr(admin_cli, "get_settings", lambda: settings)

    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    assert admin_cli.main(["create-owner"]) == 2  # too short

    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert admin_cli.main(["create-owner", "--name", "Tanish Owner"]) == 0
    cl = new_client()
    r = cl.post("/api/v1/auth/login", {"email": "owner@tanish.example", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["memberships"] == []
    assert cl.get(f"{PL}/me").status_code == 200

    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert admin_cli.main(["create-owner"]) == 2  # already exists

    new_pw = "another long passphrase 42"
    monkeypatch.setattr("sys.stdin", io.StringIO(new_pw + "\n"))
    assert admin_cli.main(["reset-owner-password"]) == 0
    assert cl.get("/api/v1/auth/me").status_code == 401  # old sign-in ended
    r = new_client().post(
        "/api/v1/auth/login", {"email": "owner@tanish.example", "password": new_pw}
    )
    assert r.status_code == 200
