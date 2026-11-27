import hashlib
import hmac
import secrets


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Only the SHA-256 of a session token is stored; the raw token lives in the cookie."""
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_for(session_token: str, secret: str) -> str:
    """CSRF token bound to the session (signed double-submit)."""
    return hmac.new(secret.encode(), b"csrf:" + session_token.encode(), hashlib.sha256).hexdigest()
