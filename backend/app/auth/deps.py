import hmac
import ipaddress
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.api.errors import AppError
from app.auth.sessions import CSRF_HEADER, SESSION_COOKIE, AuthContext, resolve_session
from app.auth.tokens import csrf_for
from app.core.config import Settings, get_settings
from app.db.session import get_db

DbDep = Annotated[Session, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _check_csrf(request: Request, settings: Settings, ctx: AuthContext) -> None:
    if request.method not in _SAFE_METHODS:
        expected = csrf_for(ctx.raw_token, settings.app_secret_key.get_secret_value())
        sent = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(sent, expected):
            raise AppError(403, "csrf_failed", "Missing or invalid CSRF token")


def current_auth(request: Request, db: DbDep, settings: SettingsDep) -> AuthContext:
    token = request.cookies.get(SESSION_COOKIE)
    ctx = resolve_session(db, settings, token) if token else None
    if ctx is None:
        raise AppError(401, "unauthenticated", "Sign in required")
    _check_csrf(request, settings, ctx)
    return ctx


def optional_auth(request: Request, db: DbDep, settings: SettingsDep) -> AuthContext | None:
    """Signed-in context if a valid session exists, else None. CSRF applies when signed in."""
    token = request.cookies.get(SESSION_COOKIE)
    ctx = resolve_session(db, settings, token) if token else None
    if ctx is not None:
        _check_csrf(request, settings, ctx)
    return ctx


AuthDep = Annotated[AuthContext, Depends(current_auth)]
OptionalAuthDep = Annotated[AuthContext | None, Depends(optional_auth)]


def client_ip(request: Request) -> str | None:
    # Best effort: uvicorn --proxy-headers resolves X-Forwarded-For. Per-email limits are the
    # primary brute-force control; Cloud Armor adds edge rate limiting at Phase 8.
    # Behind a Cloudflare Tunnel (self-hosting) the API is reachable only through Cloudflare, so
    # CF-Connecting-IP, which Cloudflare sets itself, is the visitor's real address.
    host = request.client.host if request.client else None
    if get_settings().trust_cf_connecting_ip:
        host = request.headers.get("cf-connecting-ip") or host
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None
