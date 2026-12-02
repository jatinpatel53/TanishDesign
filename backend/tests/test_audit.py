"""Audit events: written with each change, tenant scoped, append-only, readable by managers."""

from collections.abc import Callable

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import PASSWORD, Client, invite, join, member_id, org_id, signup

pytestmark = pytest.mark.db
AUDIT = "/api/v1/organization/audit-events"


def actions(cl: Client, **params: str) -> list[str]:
    r = cl.c.get(AUDIT, params=params)
    assert r.status_code == 200, r.text
    return [e["action"] for e in r.json()["items"]]


def test_register_records_user_and_org(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    r = a.c.get(AUDIT)
    items = r.json()["items"]
    assert {e["action"] for e in items} == {"user.registered", "organization.created"}
    created = next(e for e in items if e["action"] == "organization.created")
    assert created["actor"]["email"] == "a@example.com"
    assert created["metadata"] == {"name": "Org A", "kind": "company"}
    assert created["resource_id"] == org_id(a)


def test_request_id_is_stored(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    r = a.c.post(
        "/api/v1/organization/invitations",
        json={"email": "x@example.com", "role": "viewer"},
        headers={**a._h(), "X-Request-ID": "req-audit-123"},
    )
    assert r.status_code == 201
    ev = a.c.get(AUDIT, params={"action": "invitation.created"}).json()["items"][0]
    assert ev["request_id"] == "req-audit-123"
    assert ev["metadata"] == {"email": "x@example.com", "role": "viewer"}


def test_member_lifecycle_is_audited(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    token = invite(a, "e@example.com", "engineer")
    e = join(new_client, token)
    mid = member_id(a, "e@example.com")
    assert a.patch(f"/api/v1/organization/members/{mid}", {"role": "sales"}).status_code == 200
    assert a.delete(f"/api/v1/organization/members/{mid}").status_code == 204
    got = actions(a)
    for act in (
        "invitation.created",
        "invitation.accepted",
        "member.joined",
        "member.role_changed",
        "member.removed",
    ):
        assert act in got
    changed = a.c.get(AUDIT, params={"action": "member.role_changed"}).json()["items"][0]
    assert changed["metadata"]["from"] == "engineer" and changed["metadata"]["to"] == "sales"
    assert changed["actor"]["email"] == "a@example.com"
    e.c.close()


def test_failed_change_writes_no_event(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    mine = member_id(a, "a@example.com")
    r = a.patch(f"/api/v1/organization/members/{mine}", {"role": "viewer"})
    assert r.status_code == 403
    assert "member.role_changed" not in actions(a)


def test_audit_log_is_tenant_scoped(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    invite(b, "secret-hire@example.com", "engineer")
    for ev in a.c.get(AUDIT).json()["items"]:
        assert "secret-hire@example.com" not in str(ev["metadata"])
        assert ev["actor"]["email"] == "a@example.com"


def test_only_managers_can_read(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    e = join(new_client, invite(a, "e@example.com", "engineer"))
    assert e.c.get(AUDIT).status_code == 403
    assert new_client().c.get(AUDIT).status_code == 401


def test_login_logout_and_switch_are_audited(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    token = invite(b, "a@example.com", "admin")
    assert a.post("/api/v1/invitations/accept", {"token": token}).status_code == 200
    a_org = next(
        m["organization_id"] for m in a.me()["memberships"] if m["organization_name"] == "Org A"
    )
    assert a.post("/api/v1/auth/active-organization", {"organization_id": a_org}).status_code == 200
    assert "auth.organization_switched" in actions(a)
    assert (
        a.post("/api/v1/auth/active-organization", {"organization_id": org_id(b)}).status_code
        == 200
    )
    assert a.post("/api/v1/auth/logout").status_code == 204
    a2 = new_client()
    r = a2.post(
        "/api/v1/auth/login",
        {"email": "a@example.com", "password": PASSWORD},
    )
    assert r.status_code == 200
    got_b = actions(b)
    assert "auth.logout" in got_b  # a was in Org B when signing out
    assert "invitation.accepted" in got_b
    login_org = r.json()["active_organization_id"]
    viewer = a2 if login_org else None
    assert viewer is not None and "auth.login" in actions(viewer)


def test_pagination(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    for i in range(5):
        invite(a, f"p{i}@example.com", "viewer")
    seen: list[str] = []
    cursor = None
    while True:
        params = {"limit": "3"} | ({"cursor": cursor} if cursor else {})
        page = a.c.get(AUDIT, params=params).json()
        seen += [e["id"] for e in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 7  # 2 from sign-up + 5 invitations
    assert a.c.get(AUDIT, params={"cursor": "not-a-cursor!"}).status_code == 422
    assert a.c.get(AUDIT, params={"action": "nope"}).status_code == 422


def test_audit_rows_are_append_only(new_client: Callable[[], Client], clean_db: str) -> None:
    signup(new_client, "a@example.com", "Org A")
    eng = create_engine(clean_db)
    try:
        for stmt in ("UPDATE audit_events SET action = 'x'", "DELETE FROM audit_events"):
            with pytest.raises(DBAPIError), eng.begin() as c:
                c.execute(text(stmt))
        with eng.connect() as c:
            assert c.scalar(text("SELECT count(*) FROM audit_events")) == 2
    finally:
        eng.dispose()


def test_record_rejects_unknown_action_and_secret_keys() -> None:
    from app.audit import record

    with pytest.raises(ValueError, match="unknown audit action"):
        record(
            None,
            action="bogus",
            resource_type="x",
            resource_id=None,  # type: ignore[arg-type]
            organization_id=None,
            actor_user_id=None,
        )
    with pytest.raises(ValueError, match="not allowed"):
        record(
            None,
            action="auth.login",
            resource_type="x",
            resource_id=None,  # type: ignore[arg-type]
            organization_id=None,
            actor_user_id=None,
            metadata={"invite_token": "t"},
        )
