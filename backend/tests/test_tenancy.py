"""Organization context, roles, members and invitations — including cross-tenant checks."""

import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.auth.sessions import CSRF_COOKIE
from app.main import app

pytestmark = pytest.mark.db
PASSWORD = "correct horse battery staple"


class Client:
    """A browser: its own cookie jar, CSRF header added on writes."""

    def __init__(self) -> None:
        self.c = TestClient(app)

    def _h(self) -> dict[str, str]:
        tok = self.c.cookies.get(CSRF_COOKIE)
        return {"X-CSRF-Token": tok} if tok else {}

    def get(self, url: str):  # noqa: ANN201
        return self.c.get(url)

    def post(self, url: str, json: object = None):  # noqa: ANN201
        return self.c.post(url, json=json, headers=self._h())

    def patch(self, url: str, json: object):  # noqa: ANN201
        return self.c.patch(url, json=json, headers=self._h())

    def delete(self, url: str):  # noqa: ANN201
        return self.c.delete(url, headers=self._h())

    def me(self) -> dict:
        r = self.get("/api/v1/auth/me")
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def new_client(clean_db: str) -> Iterator[Callable[[], Client]]:
    made: list[Client] = []

    def make() -> Client:
        cl = Client()
        made.append(cl)
        return cl

    yield make
    for cl in made:
        cl.c.close()


def signup(make: Callable[[], Client], email: str, org: str) -> Client:
    cl = make()
    r = cl.post(
        "/api/v1/auth/register",
        {
            "email": email,
            "full_name": email.split("@")[0],
            "password": PASSWORD,
            "organization_name": org,
        },
    )
    assert r.status_code == 201, r.text
    return cl


def invite(owner: Client, email: str, role: str) -> str:
    r = owner.post("/api/v1/organization/invitations", {"email": email, "role": role})
    assert r.status_code == 201, r.text
    url = r.json()["accept_url"]
    assert "/invite#" in url
    return url.split("#", 1)[1]


def join(make: Callable[[], Client], token: str, name: str = "New Person") -> Client:
    cl = make()
    r = cl.post(
        "/api/v1/invitations/accept", {"token": token, "full_name": name, "password": PASSWORD}
    )
    assert r.status_code == 200, r.text
    return cl


def member_id(cl: Client, email: str) -> str:
    members = cl.get("/api/v1/organization/members").json()
    return next(m["membership_id"] for m in members if m["email"] == email)


def org_id(cl: Client) -> str:
    return cl.me()["active_organization_id"]


# ---------------------------------------------------------------- active organization
def test_switch_to_foreign_or_unknown_org_is_404(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    for target in (org_id(b), str(uuid.uuid4())):
        r = a.post("/api/v1/auth/active-organization", {"organization_id": target})
        assert r.status_code == 404
    assert a.me()["active_organization_id"] != org_id(b)


def test_switch_requires_csrf(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    r = a.c.post("/api/v1/auth/active-organization", json={"organization_id": org_id(a)})
    assert r.status_code == 403


def test_switch_between_own_orgs(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    a_org = org_id(a)
    token = invite(b, "a@example.com", "viewer")
    assert a.post("/api/v1/invitations/accept", {"token": token}).status_code == 200
    me = a.me()
    assert me["active_organization_id"] == org_id(b)  # accepting switches to the new org
    assert {m["organization_name"] for m in me["memberships"]} == {"Org A", "Org B"}
    r = a.post("/api/v1/auth/active-organization", {"organization_id": a_org})
    assert r.status_code == 200 and r.json()["active_organization_id"] == a_org


# ---------------------------------------------------------------- members are tenant scoped
def test_member_list_is_scoped_to_active_org(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    signup(new_client, "b@example.com", "Org B")
    emails = [m["email"] for m in a.get("/api/v1/organization/members").json()]
    assert emails == ["a@example.com"]


def test_cannot_touch_other_tenants_members_or_invitations(
    new_client: Callable[[], Client],
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    invite(b, "x@example.com", "viewer")
    b_member = member_id(b, "b@example.com")
    b_invite = b.get("/api/v1/organization/invitations").json()[0]["id"]

    assert (
        a.patch(f"/api/v1/organization/members/{b_member}", {"role": "viewer"}).status_code == 404
    )
    assert a.delete(f"/api/v1/organization/members/{b_member}").status_code == 404
    assert a.delete(f"/api/v1/organization/invitations/{b_invite}").status_code == 404
    assert a.get("/api/v1/organization/invitations").json() == []
    # B is untouched.
    assert b.get("/api/v1/organization/members").json()[0]["role"] == "owner"
    assert len(b.get("/api/v1/organization/invitations").json()) == 1


def test_org_id_in_body_is_ignored(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    r = a.post(
        "/api/v1/organization/invitations",
        {"email": "x@example.com", "role": "viewer", "organization_id": org_id(b)},
    )
    assert r.status_code == 201
    assert b.get("/api/v1/organization/invitations").json() == []
    assert len(a.get("/api/v1/organization/invitations").json()) == 1


# ---------------------------------------------------------------- invitations
def test_invite_new_person_end_to_end(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    token = invite(owner, "eng@example.com", "engineer")

    anon = new_client()
    p = anon.post("/api/v1/invitations/preview", {"token": token}).json()
    assert p == {
        "organization_name": "Sun EPC",
        "email": "eng@example.com",
        "role": "engineer",
        "status": "pending",
        "account_exists": False,
    }

    eng = join(new_client, token, "Eng")
    me = eng.me()
    assert me["user"]["email"] == "eng@example.com"
    assert me["memberships"][0]["role"] == "engineer"
    assert me["active_organization_id"] == org_id(owner)
    assert owner.get("/api/v1/organization/invitations").json() == []  # no longer pending

    # The link works once.
    r = new_client().post(
        "/api/v1/invitations/accept", {"token": token, "full_name": "X", "password": PASSWORD}
    )
    assert r.status_code == 410


def test_invite_existing_account_requires_sign_in(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    signup(new_client, "eng@example.com", "Own Co")
    token = invite(owner, "eng@example.com", "sales")
    r = new_client().post(
        "/api/v1/invitations/accept", {"token": token, "full_name": "X", "password": PASSWORD}
    )
    assert r.status_code == 409 and r.json()["code"] == "account_exists"


def test_accept_with_wrong_signed_in_email_is_rejected(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    other = signup(new_client, "other@example.com", "Other Co")
    token = invite(owner, "eng@example.com", "engineer")
    r = other.post("/api/v1/invitations/accept", {"token": token})
    assert r.status_code == 403 and r.json()["code"] == "email_mismatch"


def test_revoked_replaced_and_expired_invitations(
    new_client: Callable[[], Client], clean_db: str
) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    first = invite(owner, "p@example.com", "viewer")
    second = invite(owner, "p@example.com", "sales")  # replaces the first
    assert (
        new_client().post("/api/v1/invitations/preview", {"token": first}).json()["status"]
        == "revoked"
    )

    inv_id = owner.get("/api/v1/organization/invitations").json()[0]["id"]
    assert owner.delete(f"/api/v1/organization/invitations/{inv_id}").status_code == 204
    r = new_client().post(
        "/api/v1/invitations/accept", {"token": second, "full_name": "P", "password": PASSWORD}
    )
    assert r.status_code == 410

    third = invite(owner, "p@example.com", "viewer")
    eng = create_engine(clean_db)
    with eng.begin() as c:
        c.execute(
            text(
                "UPDATE invitations SET expires_at = now() - interval '1 second', "
                "created_at = now() - interval '8 days' WHERE status = 'pending'"
            )
        )
    eng.dispose()
    r = new_client().post(
        "/api/v1/invitations/accept", {"token": third, "full_name": "P", "password": PASSWORD}
    )
    assert r.status_code == 410 and "expired" in r.json()["message"]


def test_unknown_token_is_404(new_client: Callable[[], Client]) -> None:
    r = new_client().post("/api/v1/invitations/preview", {"token": "x" * 43})
    assert r.status_code == 404


def test_cannot_invite_existing_member(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    r = owner.post(
        "/api/v1/organization/invitations", {"email": "OWNER@example.com", "role": "viewer"}
    )
    assert r.status_code == 409 and r.json()["code"] == "already_member"


def test_invite_rejects_unknown_role(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    r = owner.post(
        "/api/v1/organization/invitations", {"email": "x@example.com", "role": "superuser"}
    )
    assert r.status_code == 422


# ---------------------------------------------------------------- roles
def test_role_rules(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    admin = join(new_client, invite(owner, "admin@example.com", "admin"))
    eng = join(new_client, invite(owner, "eng@example.com", "engineer"))
    owner_mid = member_id(owner, "owner@example.com")
    eng_mid = member_id(owner, "eng@example.com")

    # Non-managers can see members but cannot manage.
    assert eng.get("/api/v1/organization/members").status_code == 200
    assert eng.get("/api/v1/organization/invitations").status_code == 403
    r = eng.post("/api/v1/organization/invitations", {"email": "z@example.com", "role": "viewer"})
    assert r.status_code == 403
    assert (
        eng.patch(f"/api/v1/organization/members/{eng_mid}", {"role": "admin"}).status_code == 403
    )

    # Admins manage non-owners, but cannot create or touch owners.
    r = admin.post("/api/v1/organization/invitations", {"email": "o2@example.com", "role": "owner"})
    assert r.status_code == 403
    assert (
        admin.patch(f"/api/v1/organization/members/{owner_mid}", {"role": "viewer"}).status_code
        == 403
    )
    assert admin.delete(f"/api/v1/organization/members/{owner_mid}").status_code == 403
    r = admin.patch(f"/api/v1/organization/members/{eng_mid}", {"role": "catalogue_editor"})
    assert r.status_code == 200 and r.json()["role"] == "catalogue_editor"

    # Nobody changes their own membership.
    r = owner.patch(f"/api/v1/organization/members/{owner_mid}", {"role": "viewer"})
    assert r.status_code == 403 and r.json()["code"] == "cannot_change_self"


def test_removed_member_loses_access_immediately(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    eng = join(new_client, invite(owner, "eng@example.com", "engineer"))
    assert eng.get("/api/v1/organization/members").status_code == 200
    assert (
        owner.delete(
            f"/api/v1/organization/members/{member_id(owner, 'eng@example.com')}"
        ).status_code
        == 204
    )
    r = eng.get("/api/v1/organization/members")
    assert r.status_code == 403 and r.json()["code"] == "not_a_member"
    assert eng.me()["memberships"] == []

    # Re-inviting restores access with the new role.
    eng_token = invite(owner, "eng@example.com", "viewer")
    assert eng.post("/api/v1/invitations/accept", {"token": eng_token}).status_code == 200
    assert eng.me()["memberships"][0]["role"] == "viewer"


def test_second_owner_can_be_added_by_owner(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "owner@example.com", "Sun EPC")
    co = join(new_client, invite(owner, "co@example.com", "owner"))
    assert co.me()["memberships"][0]["role"] == "owner"
    # Co-owner can demote the original owner because another owner remains.
    r = co.patch(
        f"/api/v1/organization/members/{member_id(co, 'owner@example.com')}", {"role": "admin"}
    )
    assert r.status_code == 200
