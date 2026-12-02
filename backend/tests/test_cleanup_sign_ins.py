"""The daily cleanup deletes long-finished sessions and old sign-in attempts, never live ones."""

from collections.abc import Callable

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.auth.sessions import now
from app.jobs.cleanup import prune_sign_ins
from tests.clients import Client, signup


@pytest.mark.db
def test_prune_keeps_live_sessions(new_client: Callable[[], Client], clean_db: str) -> None:
    live = signup(new_client, "live@example.com", "Live Co")
    old = signup(new_client, "old@example.com", "Old Co")
    old_id = old.me()["user"]["id"]
    bad = new_client().post(
        "/api/v1/auth/login", {"email": "live@example.com", "password": "wrong password!"}
    )
    assert bad.status_code == 401

    eng = create_engine(clean_db)
    with eng.begin() as c:
        c.execute(
            text(
                "UPDATE sessions SET last_seen_at = now() - interval '40 days', "
                "expires_at = now() - interval '35 days' WHERE user_id = :u"
            ),
            {"u": old_id},
        )
        c.execute(text("UPDATE login_attempts SET created_at = now() - interval '31 days'"))
    try:
        with Session(eng) as db:
            assert prune_sign_ins(db, now()) == (1, 1)
    finally:
        eng.dispose()

    assert live.get("/api/v1/auth/me").status_code == 200
    assert old.get("/api/v1/auth/me").status_code == 401
