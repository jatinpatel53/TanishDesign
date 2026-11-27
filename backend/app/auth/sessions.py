"""Server-side sessions. The browser holds an opaque random token in an HttpOnly cookie;
the database holds only its SHA-256 hash."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth.tokens import csrf_for, hash_token, new_token
from app.core.config import Settings
from app.db.models import Membership, User, UserSession

SESSION_COOKIE = "tsdc_session"
CSRF_COOKIE = "tsdc_csrf"
CSRF_HEADER = "X-CSRF-Token"
_TOUCH_EVERY = timedelta(minutes=5)


@dataclass(frozen=True)
class AuthContext:
    session: UserSession
    user: User
    raw_token: str


def now() -> datetime:
    return datetime.now(UTC)


def default_organization(db: Session, user_id: object) -> object | None:
    return db.scalar(
        select(Membership.organization_id)
        .where(Membership.user_id == user_id, Membership.status == "active")
        .order_by(Membership.created_at)
        .limit(1)
    )


def create_session(
    db: Session,
    settings: Settings,
    user: User,
    *,
    ip: str | None,
    user_agent: str | None,
) -> tuple[UserSession, str]:
    token = new_token()
    sess = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        active_organization_id=default_organization(db, user.id),
        ip_address=ip,
        user_agent=(user_agent or "")[:512] or None,
        expires_at=now() + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(sess)
    db.flush()
    return sess, token


def resolve_session(db: Session, settings: Settings, token: str) -> AuthContext | None:
    t = now()
    row = db.execute(
        select(UserSession, User)
        .join(User, User.id == UserSession.user_id)
        .where(
            UserSession.token_hash == hash_token(token),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > t,
            UserSession.last_seen_at > t - timedelta(hours=settings.session_idle_hours),
            User.status == "active",
        )
    ).first()
    if row is None:
        return None
    sess, user = row
    if t - sess.last_seen_at > _TOUCH_EVERY:
        sess.last_seen_at = t
        db.commit()
    return AuthContext(session=sess, user=user, raw_token=token)


def revoke_session(db: Session, sess: UserSession) -> None:
    sess.revoked_at = now()


def revoke_all_for_user(db: Session, user_id: object) -> None:
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now())
    )


def set_session_cookies(response: Response, settings: Settings, token: str) -> None:
    max_age = settings.session_ttl_hours * 3600
    common = {"max_age": max_age, "secure": settings.cookie_secure, "samesite": "lax", "path": "/"}
    response.set_cookie(SESSION_COOKIE, token, httponly=True, **common)  # type: ignore[arg-type]
    # Readable by the web app so it can echo it in the X-CSRF-Token header.
    response.set_cookie(
        CSRF_COOKIE,
        csrf_for(token, settings.app_secret_key.get_secret_value()),
        httponly=False,
        **common,  # type: ignore[arg-type]
    )


def clear_session_cookies(response: Response, settings: Settings) -> None:
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(name, path="/", secure=settings.cookie_secure, samesite="lax")
