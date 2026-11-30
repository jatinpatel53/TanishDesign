from collections.abc import Iterator
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.auth.sessions import CSRF_COOKIE, SESSION_COOKIE
from app.auth.tokens import hash_token
from app.main import app

pytestmark = pytest.mark.db

PASSWORD = "correct horse battery staple"


@pytest.fixture
def client(clean_db: str) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def register(c: TestClient, email: str = "asha@example.com", org: str = "Asha Solar") -> dict:
    r = c.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Asha", "password": PASSWORD, "organization_name": org},
    )
    assert r.status_code == 201, r.text
    return r.json()


def csrf(c: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": c.cookies[CSRF_COOKIE]}


def sql(url: str, q: str, **params: object) -> list:
    eng = create_engine(url)
    with eng.begin() as conn:
        result = conn.execute(text(q), params)
        rows = list(result) if result.returns_rows else []
    eng.dispose()
    return rows


def test_readyz_reports_migration(client: TestClient) -> None:
    r = client.get("/readyz")
    assert r.status_code == 200, r.text
    assert r.json()["checks"] == {"database": "ok", "migration": "0013"}


def test_register_creates_owner_org_and_session(client: TestClient, clean_db: str) -> None:
    me = register(client)
    assert me["user"]["email"] == "asha@example.com"
    assert len(me["memberships"]) == 1
    assert me["memberships"][0]["role"] == "owner"
    assert me["active_organization_id"] == me["memberships"][0]["organization_id"]
    assert client.cookies.get(SESSION_COOKIE)

    r = client.get("/api/v1/auth/me")
    assert r.status_code == 200
    assert r.json()["user"]["id"] == me["user"]["id"]


def test_password_and_token_never_stored_in_clear(client: TestClient, clean_db: str) -> None:
    register(client)
    token = client.cookies[SESSION_COOKIE]
    [(pw_hash,)] = sql(clean_db, "SELECT password_hash FROM users")
    assert pw_hash.startswith("$argon2id$") and PASSWORD not in pw_hash
    stored = [r[0] for r in sql(clean_db, "SELECT token_hash FROM sessions")]
    assert token not in stored and hash_token(token) in stored


def test_session_cookie_flags(client: TestClient) -> None:
    r = client.post(
        "/api/v1/auth/register",
        json={
            "email": "f@example.com",
            "full_name": "F",
            "password": PASSWORD,
            "organization_name": "F",
        },
    )
    cookies = r.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith(SESSION_COOKIE + "="))
    assert "HttpOnly" in session_cookie and "SameSite=lax" in session_cookie
    csrf_cookie = next(c for c in cookies if c.startswith(CSRF_COOKIE + "="))
    assert "HttpOnly" not in csrf_cookie


def test_duplicate_email_case_insensitive(client: TestClient) -> None:
    register(client)
    r = client.post(
        "/api/v1/auth/register",
        json={
            "email": "ASHA@example.com",
            "full_name": "X",
            "password": PASSWORD,
            "organization_name": "X",
        },
    )
    assert r.status_code == 409
    assert r.json()["code"] == "email_taken"


@pytest.mark.parametrize("password", ["Tiny#pw1", "x" * 129])
def test_password_length_rules(client: TestClient, password: str) -> None:
    r = client.post(
        "/api/v1/auth/register",
        json={
            "email": "p@example.com",
            "full_name": "P",
            "password": password,
            "organization_name": "P",
        },
    )
    assert r.status_code == 422
    assert password not in r.text  # submitted values are not echoed


def test_login_logout_flow(client: TestClient) -> None:
    register(client)
    client.cookies.clear()
    assert client.get("/api/v1/auth/me").status_code == 401

    r = client.post("/api/v1/auth/login", json={"email": "Asha@Example.com", "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert client.get("/api/v1/auth/me").status_code == 200

    old = client.cookies[SESSION_COOKIE]
    r = client.post("/api/v1/auth/logout", headers=csrf(client))
    assert r.status_code == 204
    client.cookies.set(SESSION_COOKIE, old)  # replaying the old cookie must fail
    assert client.get("/api/v1/auth/me").status_code == 401


def test_wrong_password_and_unknown_email_look_the_same(client: TestClient) -> None:
    register(client)
    client.cookies.clear()
    a = client.post("/api/v1/auth/login", json={"email": "asha@example.com", "password": "nope"})
    b = client.post("/api/v1/auth/login", json={"email": "who@example.com", "password": "nope"})
    assert a.status_code == b.status_code == 401
    assert a.json()["code"] == b.json()["code"] == "invalid_credentials"
    assert a.json()["message"] == b.json()["message"]


def test_login_rate_limited_per_email(client: TestClient) -> None:
    register(client)
    client.cookies.clear()
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"email": "asha@example.com", "password": "x"})
        assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": "asha@example.com", "password": PASSWORD})
    assert r.status_code == 429
    assert r.json()["code"] == "too_many_attempts"


def test_logout_requires_csrf_token(client: TestClient) -> None:
    register(client)
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 403
    assert r.json()["code"] == "csrf_failed"
    r = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "forged"})
    assert r.status_code == 403
    assert client.get("/api/v1/auth/me").status_code == 200  # still signed in


def test_expired_and_idle_sessions_rejected(client: TestClient, clean_db: str) -> None:
    register(client)
    sql(clean_db, "UPDATE sessions SET expires_at = now() - interval '1 second'")
    assert client.get("/api/v1/auth/me").status_code == 401

    client.cookies.clear()
    client.post("/api/v1/auth/login", json={"email": "asha@example.com", "password": PASSWORD})
    sql(
        clean_db,
        "UPDATE sessions SET last_seen_at = now() - :idle WHERE revoked_at IS NULL",
        idle=timedelta(hours=25),
    )
    assert client.get("/api/v1/auth/me").status_code == 401


def test_disabled_user_loses_access(client: TestClient, clean_db: str) -> None:
    register(client)
    sql(clean_db, "UPDATE users SET status = 'disabled'")
    assert client.get("/api/v1/auth/me").status_code == 401
    client.cookies.clear()
    r = client.post("/api/v1/auth/login", json={"email": "asha@example.com", "password": PASSWORD})
    assert r.status_code == 401


def test_me_lists_only_own_memberships(client: TestClient) -> None:
    a = register(client, "a@example.com", "Org A")
    client.cookies.clear()
    b = register(client, "b@example.com", "Org B")
    assert [m["organization_name"] for m in b["memberships"]] == ["Org B"]
    assert a["memberships"][0]["organization_id"] != b["memberships"][0]["organization_id"]
