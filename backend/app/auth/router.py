import logging
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.audit import record
from app.auth.deps import AuthDep, DbDep, SettingsDep, client_ip
from app.auth.owner import is_platform_owner
from app.auth.passwords import hash_password, needs_rehash, verify_password
from app.auth.schemas import LoginIn, MembershipOut, MeOut, RegisterIn, UserOut
from app.auth.sessions import (
    clear_session_cookies,
    create_session,
    now,
    revoke_session,
    set_session_cookies,
)
from app.core.config import Settings
from app.db.models import LoginAttempt, Membership, Organization, User, UserSession
from app.tsd import service as tsd_service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
log = logging.getLogger(__name__)


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "org"
    return f"{base}-{secrets.token_hex(3)}"


def me_response(db: Session, settings: Settings, user: User, sess: UserSession) -> MeOut:
    rows = db.execute(
        select(
            Membership.role,
            Organization.id,
            Organization.name,
            Organization.slug,
            Organization.kind,
        )
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.user_id == user.id,
            Membership.status == "active",
            Organization.status == "active",
        )
        .order_by(Organization.name)
    ).all()
    # The active organization may have gone away (membership removed, org suspended).
    # Fall back to the first remaining one so the session never points at a lost tenant.
    valid = {r[1] for r in rows}
    fallback = rows[0][1] if rows else None
    if sess.active_organization_id not in valid and sess.active_organization_id != fallback:
        sess.active_organization_id = fallback
        db.commit()
    org = sess.active_organization_id
    kinds = {r[1]: r[4] for r in rows}
    return MeOut(
        user=UserOut(id=user.id, email=user.email, full_name=user.full_name),
        active_organization_id=org,
        memberships=[
            MembershipOut(
                organization_id=oid,
                organization_name=name,
                organization_slug=slug,
                role=role,
                organization_kind=kind,
            )
            for role, oid, name, slug, kind in rows
        ],
        platform_admin=is_platform_owner(db, settings, user),
        tsd_stock=org is not None
        and kinds.get(org) == "company"
        and tsd_service.access(db, org).allowed,
    )


def _too_many_failures(db: Session, settings: Settings, email: str, ip: str | None) -> bool:
    since = now() - timedelta(minutes=settings.login_window_minutes)
    by_email = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.email == email,
            LoginAttempt.succeeded.is_(False),
            LoginAttempt.created_at > since,
        )
    )
    if (by_email or 0) >= settings.login_max_failures_per_email:
        return True
    if ip is None:
        return False
    by_ip = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.ip_address == ip,
            LoginAttempt.succeeded.is_(False),
            LoginAttempt.created_at > since,
        )
    )
    return (by_ip or 0) >= settings.login_max_failures_per_ip


def create_account(
    db: Session,
    settings: Settings,
    request: Request,
    body: RegisterIn,
    *,
    kind: str = "company",
) -> tuple[User, Organization, UserSession, str]:
    """The user, their new organization, an owner membership and a session. Not committed:
    the caller adds anything else that belongs to the sign-up, commits, then sets the cookies."""
    user = User(
        email=body.email,
        full_name=body.full_name,
        password_hash=hash_password(body.password),
        status="active",
    )
    org = Organization(
        name=body.organization_name, slug=_slugify(body.organization_name), kind=kind
    )
    db.add_all([user, org])
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "email_taken", "An account with this email already exists") from exc
    db.add(Membership(organization_id=org.id, user_id=user.id, role="owner", status="active"))
    db.flush()
    record(
        db,
        action="user.registered",
        resource_type="user",
        resource_id=user.id,
        organization_id=org.id,
        actor_user_id=user.id,
    )
    record(
        db,
        action="organization.created",
        resource_type="organization",
        resource_id=org.id,
        organization_id=org.id,
        actor_user_id=user.id,
        metadata={"name": org.name, "kind": kind},
    )
    sess, token = create_session(
        db, settings, user, ip=client_ip(request), user_agent=request.headers.get("user-agent")
    )
    return user, org, sess, token


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterIn, request: Request, response: Response, db: DbDep, settings: SettingsDep
) -> MeOut:
    """Self-service sign-up: creates the user, a new company, and an owner membership."""
    user, _org, sess, token = create_account(db, settings, request, body)
    db.commit()
    set_session_cookies(response, settings, token)
    log.info("user registered", extra={"fields": {"user_id": str(user.id)}})
    return me_response(db, settings, user, sess)


@router.post("/login")
def login(
    body: LoginIn, request: Request, response: Response, db: DbDep, settings: SettingsDep
) -> MeOut:
    ip = client_ip(request)
    email = str(body.email)
    if _too_many_failures(db, settings, email, ip):
        raise AppError(429, "too_many_attempts", "Too many failed sign-in attempts. Try later.")

    user = db.scalar(select(User).where(User.email == email))
    ok = verify_password(user.password_hash if user else None, body.password)
    ok = ok and user is not None and user.status == "active"
    db.add(LoginAttempt(email=email, ip_address=ip, succeeded=ok))
    if not ok or user is None:
        db.commit()
        # Same message whether the email exists or not.
        raise AppError(401, "invalid_credentials", "Email or password is incorrect")

    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    sess, token = create_session(
        db, settings, user, ip=ip, user_agent=request.headers.get("user-agent")
    )
    record(
        db,
        action="auth.login",
        resource_type="session",
        resource_id=sess.id,
        organization_id=sess.active_organization_id,
        actor_user_id=user.id,
    )
    db.commit()
    set_session_cookies(response, settings, token)
    return me_response(db, settings, user, sess)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(auth: AuthDep, response: Response, db: DbDep, settings: SettingsDep) -> None:
    revoke_session(db, auth.session)
    record(
        db,
        action="auth.logout",
        resource_type="session",
        resource_id=auth.session.id,
        organization_id=auth.session.active_organization_id,
        actor_user_id=auth.user.id,
    )
    db.commit()
    clear_session_cookies(response, settings)


@router.get("/me")
def me(auth: AuthDep, db: DbDep, settings: SettingsDep) -> MeOut:
    return me_response(db, settings, auth.user, auth.session)
