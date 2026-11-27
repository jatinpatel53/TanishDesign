"""Tenant isolation matrix (Phase 1.5). Org A's users must not read or change anything in
Org B, whatever IDs they put in paths or bodies, and failed attempts must leave no trace."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, text

from tests.clients import Client, invite, join, member_id, org_id, signup

pytestmark = pytest.mark.db


@dataclass
class World:
    a: Client  # owner of Org A
    b: Client  # owner of Org B
    b_eng: Client  # engineer in Org B
    dual: Client  # admin in Org A, viewer in Org B, active in Org A
    org_a: str
    org_b: str
    b_owner_mid: str
    b_eng_mid: str
    b_invite_id: str


def snapshot(owner: Client) -> tuple[list[tuple[str, str]], list[str], int]:
    """Everything an owner can see about their organization."""
    members = sorted(
        (m["email"], m["role"]) for m in owner.get("/api/v1/organization/members").json()
    )
    invites = sorted(i["id"] for i in owner.get("/api/v1/organization/invitations").json())
    audit = owner.get("/api/v1/organization/audit-events?limit=200").json()["items"]
    return members, invites, len(audit)


@pytest.fixture
def world(new_client: Callable[[], Client]) -> World:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    b_eng = join(new_client, invite(b, "be@example.com", "engineer"), "B Engineer")
    dual = join(new_client, invite(a, "dual@example.com", "admin"), "Dual Member")
    assert (
        dual.post(
            "/api/v1/invitations/accept", {"token": invite(b, "dual@example.com", "viewer")}
        ).status_code
        == 200
    )
    assert (
        dual.post("/api/v1/auth/active-organization", {"organization_id": org_id(a)}).status_code
        == 200
    )
    r = b.post(
        "/api/v1/organization/invitations", {"email": "pending@example.com", "role": "sales"}
    )
    assert r.status_code == 201
    return World(
        a=a,
        b=b,
        b_eng=b_eng,
        dual=dual,
        org_a=org_id(a),
        org_b=org_id(b),
        b_owner_mid=member_id(b, "b@example.com"),
        b_eng_mid=member_id(b, "be@example.com"),
        b_invite_id=r.json()["id"],
    )


def attempts(w: World) -> list[tuple[str, str, dict[str, object] | None]]:
    """Every write an attacker in Org A might try against Org B."""
    out: list[tuple[str, str, dict[str, object] | None]] = []
    for mid in (w.b_eng_mid, w.b_owner_mid, w.org_b, str(uuid.uuid4())):
        out.append(("PATCH", f"/api/v1/organization/members/{mid}", {"role": "viewer"}))
        out.append(("DELETE", f"/api/v1/organization/members/{mid}", None))
    for iid in (w.b_invite_id, str(uuid.uuid4())):
        out.append(("DELETE", f"/api/v1/organization/invitations/{iid}", None))
    return out


def send(cl: Client, method: str, url: str, body: dict[str, object] | None) -> int:
    if method == "PATCH":
        return cl.patch(url, body or {}).status_code
    if method == "DELETE":
        return cl.delete(url).status_code
    return cl.post(url, body).status_code


@pytest.mark.parametrize("who", ["a", "dual"])
def test_foreign_ids_are_404_and_change_nothing(world: World, who: str) -> None:
    attacker: Client = getattr(world, who)
    before = snapshot(world.b)
    for method, url, body in attempts(world):
        assert send(attacker, method, url, body) == 404, (who, method, url)
    assert snapshot(world.b) == before  # no member, invitation or audit change in Org B


def test_switching_to_foreign_org_is_404(world: World) -> None:
    for target in (world.org_b, str(uuid.uuid4()), world.b_eng_mid):
        r = world.a.post("/api/v1/auth/active-organization", {"organization_id": target})
        assert r.status_code == 404
    assert world.a.me()["active_organization_id"] == world.org_a


@pytest.mark.parametrize(
    "bad", ["not-a-uuid", "1 OR 1=1", "00000000-0000-0000-0000-00000000000g", "..%2F..%2Fetc"]
)
def test_malformed_ids_are_rejected(world: World, bad: str) -> None:
    assert world.a.patch(f"/api/v1/organization/members/{bad}", {"role": "viewer"}).status_code in (
        404,
        422,
    )
    assert world.a.delete(f"/api/v1/organization/invitations/{bad}").status_code in (404, 422)
    r = world.a.post("/api/v1/auth/active-organization", {"organization_id": bad})
    assert r.status_code == 422


@pytest.mark.parametrize(
    ("url", "body"),
    [
        ("/api/v1/organization/invitations", {"email": "x@example.com", "role": "viewer"}),
        ("/api/v1/auth/active-organization", {}),
    ],
)
def test_smuggled_tenant_fields_are_refused(
    world: World, url: str, body: dict[str, object]
) -> None:
    for extra in (
        {"organization_id": world.org_b},
        {"user_id": str(uuid.uuid4())},
        {"role_override": "owner"},
    ):
        payload = {**body, **extra}
        if url.endswith("active-organization"):
            payload["organization_id"] = world.org_a
            payload.setdefault("user_id", str(uuid.uuid4()))
        assert world.a.post(url, payload).status_code == 422, payload


def test_reads_never_include_other_tenants(world: World) -> None:
    b_emails = {"b@example.com", "be@example.com", "pending@example.com"}
    for cl in (world.a, world.dual):
        members = {m["email"] for m in cl.get("/api/v1/organization/members").json()}
        invites = {i["email"] for i in cl.get("/api/v1/organization/invitations").json()}
        audit = cl.get("/api/v1/organization/audit-events?limit=200").json()["items"]
        assert not (members - {"a@example.com", "dual@example.com"})
        assert not (invites & b_emails)
        assert all(str(e["metadata"]).find("pending@example.com") == -1 for e in audit)
        assert all(e["actor"] is None or e["actor"]["email"] != "b@example.com" for e in audit)


def test_role_follows_the_active_org(world: World) -> None:
    # dual is an admin in A but only a viewer in B.
    assert world.dual.get("/api/v1/organization/invitations").status_code == 200
    assert (
        world.dual.post(
            "/api/v1/auth/active-organization", {"organization_id": world.org_b}
        ).status_code
        == 200
    )
    assert world.dual.get("/api/v1/organization/invitations").status_code == 403
    assert world.dual.get("/api/v1/organization/audit-events").status_code == 403
    r = world.dual.patch(f"/api/v1/organization/members/{world.b_eng_mid}", {"role": "viewer"})
    assert r.status_code == 403
    assert {
        m["role"]
        for m in world.b.get("/api/v1/organization/members").json()
        if m["email"] == "be@example.com"
    } == {"engineer"}


def test_removed_member_loses_access_on_next_request(world: World) -> None:
    assert world.b_eng.get("/api/v1/organization/members").status_code == 200
    assert world.b.delete(f"/api/v1/organization/members/{world.b_eng_mid}").status_code == 204
    assert world.b_eng.get("/api/v1/organization/members").status_code == 403
    me = world.b_eng.me()  # session still valid, but points at no organization now
    assert me["memberships"] == [] and me["active_organization_id"] is None
    r = world.b_eng.post("/api/v1/auth/active-organization", {"organization_id": world.org_b})
    assert r.status_code == 404


def test_removed_from_one_org_falls_back_to_another(world: World) -> None:
    assert (
        world.dual.post(
            "/api/v1/auth/active-organization", {"organization_id": world.org_b}
        ).status_code
        == 200
    )
    dual_mid = member_id(world.b, "dual@example.com")
    assert world.b.delete(f"/api/v1/organization/members/{dual_mid}").status_code == 204
    assert world.dual.me()["active_organization_id"] == world.org_a
    assert world.dual.get("/api/v1/organization/members").status_code == 200


def test_suspended_org_blocks_its_members(world: World, clean_db: str) -> None:
    eng = create_engine(clean_db)
    with eng.begin() as c:
        c.execute(
            text("UPDATE organizations SET status = 'suspended' WHERE id = :id"),
            {"id": world.org_b},
        )
    eng.dispose()
    assert world.b.get("/api/v1/organization/members").status_code == 403
    assert world.b.me()["memberships"] == []
    assert world.a.get("/api/v1/organization/members").status_code == 200
