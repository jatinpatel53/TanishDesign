"""The visitor address used for sign-in rate limits."""

import pytest
from starlette.requests import Request

from app.auth import deps
from app.core.config import get_settings


def _req(headers: dict[str, str]) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": ("172.18.0.5", 50000),
        }
    )


def test_cf_connecting_ip_is_ignored_unless_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _req({"CF-Connecting-IP": "203.0.113.7"})
    assert deps.client_ip(r) == "172.18.0.5"  # forgeable header ignored by default

    trusted = get_settings().model_copy(update={"trust_cf_connecting_ip": True})
    monkeypatch.setattr(deps, "get_settings", lambda: trusted)
    assert deps.client_ip(r) == "203.0.113.7"
    assert deps.client_ip(_req({})) == "172.18.0.5"
    assert deps.client_ip(_req({"CF-Connecting-IP": "not-an-ip"})) is None
