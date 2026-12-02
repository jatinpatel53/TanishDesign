"""Test helpers: a cookie-jar client per simulated browser, plus sign-up/invite shortcuts."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.auth.sessions import CSRF_COOKIE
from app.main import app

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

    def put(self, url: str, json: object):  # noqa: ANN201
        return self.c.put(url, json=json, headers=self._h())

    def delete(self, url: str):  # noqa: ANN201
        return self.c.delete(url, headers=self._h())

    def me(self) -> dict:
        r = self.get("/api/v1/auth/me")
        assert r.status_code == 200, r.text
        return r.json()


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
