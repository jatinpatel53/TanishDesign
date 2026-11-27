from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_healthz_needs_no_dependencies() -> None:
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.headers["X-Request-ID"]


def test_request_id_is_echoed_when_safe() -> None:
    r = client.get("/healthz", headers={"X-Request-ID": "abc-123"})
    assert r.headers["X-Request-ID"] == "abc-123"
    r = client.get("/healthz", headers={"X-Request-ID": "bad id <script>"})
    assert r.headers["X-Request-ID"] != "bad id <script>"


def test_error_envelope_on_404() -> None:
    r = client.get("/nope")
    assert r.status_code == 404
    body = r.json()
    assert body["code"] == "not_found"
    assert "request_id" in body
