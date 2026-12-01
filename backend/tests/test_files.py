"""File uploads: policy checks, verification after upload, tenant scoping, audit."""

import os
import urllib.request
from collections.abc import Callable, Iterator

import pytest

from app.core.config import get_settings
from app.main import app
from app.storage.blobstore import (
    EmulatorBlobStore,
    GcsBlobStore,
    content_disposition,
    get_blobstore,
)
from app.storage.policy import _is_text, clean_filename
from tests.clients import Client, invite, join, signup
from tests.fake_blobstore import MemoryBlobStore

PDF = b"%PDF-1.7\n" + b"x" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50
FILES = "/api/v1/organization/files"


@pytest.fixture
def store() -> Iterator[MemoryBlobStore]:
    mem = MemoryBlobStore()
    app.dependency_overrides[get_blobstore] = lambda: mem
    yield mem
    app.dependency_overrides.pop(get_blobstore, None)


def start(
    cl: Client,
    purpose: str = "datasheet",
    ctype: str = "application/pdf",
    size: int = len(PDF),
    name: str = "panel.pdf",
):  # noqa: ANN201
    return cl.post(
        FILES, {"purpose": purpose, "filename": name, "content_type": ctype, "size_bytes": size}
    )


def key_of(store: MemoryBlobStore, cl: Client, file_id: str) -> str:
    org = cl.me()["active_organization_id"]
    return f"org/{org}/datasheet/{file_id}"


# ---------------------------------------------------------------- pure helpers
def test_clean_filename() -> None:
    assert clean_filename("../../etc/passwd") == "passwd"
    assert clean_filename("C:\\x\\Data sheet.pdf") == "Data sheet.pdf"
    assert clean_filename("a\x00b\nc.pdf") == "a_b_c.pdf"
    assert clean_filename("...") == "file"
    assert len(clean_filename("a" * 400)) == 255


def test_content_disposition_is_attachment_and_safe() -> None:
    cd = content_disposition('Mödul "x";.pdf')
    assert cd.startswith('attachment; filename="M_dul _x__.pdf"')
    assert "filename*=UTF-8''M%C3%B6dul%20%22x%22%3B.pdf" in cd


def test_text_check_allows_cut_multibyte_but_not_binary() -> None:
    assert _is_text("model,wattage\nभारत".encode()[:-1])
    assert not _is_text(b"abc\x00def")


# ---------------------------------------------------------------- request policy
@pytest.mark.db
def test_request_upload_returns_direct_upload(
    new_client: Callable[[], Client], store: MemoryBlobStore
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    r = start(a, name="../../secret/../Panel Spec.pdf")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["file"]["status"] == "pending"
    assert body["file"]["filename"] == "Panel Spec.pdf"
    assert body["upload"]["headers"]["x-goog-content-length-range"] == f"{len(PDF)},{len(PDF)}"
    assert "Panel" not in body["upload"]["url"]  # the object key never holds user text


@pytest.mark.db
@pytest.mark.parametrize(
    ("purpose", "ctype", "size", "code"),
    [
        ("datasheet", "text/html", 100, "file_type_not_allowed"),
        ("datasheet", "application/pdf", 26 * 1024 * 1024, "file_too_large"),
        ("product_image", "image/svg+xml", 100, "file_type_not_allowed"),
        ("catalogue_import", "application/vnd.ms-excel", 100, "file_type_not_allowed"),
    ],
)
def test_request_upload_policy(
    new_client: Callable[[], Client],
    store: MemoryBlobStore,
    purpose: str,
    ctype: str,
    size: int,
    code: str,
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    r = start(a, purpose, ctype, size)
    assert r.status_code == 422 and r.json()["code"] == code


@pytest.mark.db
def test_request_upload_roles(new_client: Callable[[], Client], store: MemoryBlobStore) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    viewer = join(new_client, invite(a, "v@example.com", "viewer"))
    eng = join(new_client, invite(a, "e@example.com", "engineer"))
    assert start(viewer).status_code == 403
    assert start(eng).status_code == 201
    assert start(eng, "catalogue_import", "text/csv", 10, "x.csv").status_code == 403
    assert start(a, "catalogue_import", "text/csv", 10, "x.csv").status_code == 201
    assert start(a, size=0).status_code == 422


# ---------------------------------------------------------------- complete
@pytest.mark.db
def test_complete_verifies_and_audits(
    new_client: Callable[[], Client], store: MemoryBlobStore
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    fid = start(a).json()["file"]["id"]
    assert a.post(f"{FILES}/{fid}/complete").status_code == 409  # nothing uploaded yet
    store.put(key_of(store, a, fid), PDF, "application/pdf")
    r = a.post(f"{FILES}/{fid}/complete")
    assert r.status_code == 200 and r.json()["status"] == "ready", r.text
    assert a.post(f"{FILES}/{fid}/complete").status_code == 200  # idempotent
    got = a.get(f"{FILES}/{fid}").json()
    assert got["download_url"].startswith("memory://download/")
    ev = a.get("/api/v1/organization/audit-events?action=file.uploaded").json()["items"]
    assert len(ev) == 1 and ev[0]["metadata"]["filename"] == "panel.pdf"


@pytest.mark.db
@pytest.mark.parametrize(
    ("data", "ctype", "reason"),
    [
        (PDF[:-1], "application/pdf", "size does not match"),
        (PDF, "text/html", "type does not match"),
        (b"<html>" + b"x" * (len(PDF) - 6), "application/pdf", "content does not match"),
    ],
)
def test_bad_upload_is_rejected_and_deleted(
    new_client: Callable[[], Client], store: MemoryBlobStore, data: bytes, ctype: str, reason: str
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    fid = start(a).json()["file"]["id"]
    key = key_of(store, a, fid)
    store.put(key, data, ctype)
    r = a.post(f"{FILES}/{fid}/complete")
    assert r.status_code == 422 and reason in r.json()["message"]
    assert key not in store.objects
    assert a.get(f"{FILES}/{fid}").json()["status"] == "rejected"
    assert a.get(f"{FILES}/{fid}").json()["download_url"] is None
    assert a.post(f"{FILES}/{fid}/complete").status_code == 422
    assert a.get("/api/v1/organization/audit-events?action=file.rejected").json()["items"]


@pytest.mark.db
def test_files_are_tenant_and_uploader_scoped(
    new_client: Callable[[], Client], store: MemoryBlobStore
) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    colleague = join(new_client, invite(a, "c@example.com", "engineer"))
    fid = start(a).json()["file"]["id"]
    store.put(key_of(store, a, fid), PDF, "application/pdf")
    assert b.get(f"{FILES}/{fid}").status_code == 404
    assert b.post(f"{FILES}/{fid}/complete").status_code == 404
    assert (
        colleague.post(f"{FILES}/{fid}/complete").status_code == 404
    )  # only the uploader completes
    assert a.post(f"{FILES}/{fid}/complete").status_code == 200
    assert colleague.get(f"{FILES}/{fid}").json()["download_url"]  # colleagues can read it
    assert b.get(f"{FILES}/{fid}").status_code == 404


# ---------------------------------------------------------------- real emulator
@pytest.mark.db
@pytest.mark.skipif(not os.environ.get("GCS_EMULATOR_HOST"), reason="set GCS_EMULATOR_HOST")
def test_round_trip_through_emulator(new_client: Callable[[], Client]) -> None:
    # Inside compose the browser-facing URL (localhost:4443) is not reachable from the API
    # container, so this test talks to the emulator on its internal address for both.
    settings = get_settings().model_copy(update={"gcs_emulator_public_url": None})
    emu = EmulatorBlobStore(settings)
    app.dependency_overrides[get_blobstore] = lambda: emu
    a = signup(new_client, "a@example.com", "Org A")
    created = start(a).json()
    up = created["upload"]
    req = urllib.request.Request(up["url"], data=PDF, method=up["method"], headers=up["headers"])  # noqa: S310
    with urllib.request.urlopen(req, timeout=10) as res:  # noqa: S310 - local emulator
        assert res.status == 200
    fid = created["file"]["id"]
    assert a.post(f"{FILES}/{fid}/complete").json()["status"] == "ready"
    url = a.get(f"{FILES}/{fid}").json()["download_url"]
    with urllib.request.urlopen(url, timeout=10) as res:  # noqa: S310
        assert res.read() == PDF
    app.dependency_overrides.pop(get_blobstore, None)


# ---------------------------------------------------------------- real GCS signing (offline)
def test_gcs_signed_urls_bind_type_size_and_disposition() -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from google.cloud import storage
    from google.oauth2 import service_account

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    creds = service_account.Credentials.from_service_account_info(
        {
            "type": "service_account",
            "client_email": "tsdc-api@example-project.iam.gserviceaccount.com",
            "private_key": pem,
            "token_uri": "https://oauth2.googleapis.com/token",
            "project_id": "example-project",
        }
    )
    settings = get_settings().model_copy(update={"gcs_bucket_files": "tsdc-files-test"})
    gcs = GcsBlobStore(settings, storage.Client(project="example-project", credentials=creds))
    up = gcs.presign_upload("org/1/datasheet/2", "application/pdf", 1234)
    assert up.method == "PUT"
    assert up.url.startswith("https://storage.googleapis.com/tsdc-files-test/org/1/datasheet/2?")
    assert "X-Goog-Algorithm=GOOG4-RSA-SHA256" in up.url
    signed = up.url.split("X-Goog-SignedHeaders=")[1].split("&")[0]
    assert "content-type" in signed and "x-goog-content-length-range" in signed
    assert up.headers == {
        "Content-Type": "application/pdf",
        "x-goog-content-length-range": "1234,1234",
    }
    down = gcs.presign_download("org/1/datasheet/2", "Panel.pdf", "application/pdf")
    assert "response-content-disposition=attachment" in down
    assert "X-Goog-Expires=300" in down


def test_local_store_signed_links(tmp_path, new_client) -> None:  # noqa: ANN001
    """Self-hosting (ADR-0003): the full upload flow against files in a folder."""
    from app.storage.localstore import LocalBlobStore

    s = get_settings().model_copy(
        update={"storage_backend": "local", "local_storage_dir": str(tmp_path)}
    )
    local = LocalBlobStore(s)
    app.dependency_overrides[get_blobstore] = lambda: local
    try:
        owner = signup(new_client, "local@example.com", "Local Store Co")
        r = start(owner)
        assert r.status_code == 201, r.text
        up = r.json()["upload"]
        path = up["url"].split("://", 1)[1].split("/", 1)[1]
        token_path = "/" + path
        assert up["method"] == "PUT" and token_path.startswith("/api/v1/blobs/")
        anon = new_client()
        # wrong type, wrong size, and a tampered token are all refused
        bad = anon.c.put(token_path, content=PDF, headers={"Content-Type": "image/png"})
        assert bad.status_code == 422
        pdf_h = {"Content-Type": "application/pdf"}
        bad = anon.c.put(token_path, content=PDF + b"x", headers=pdf_h)
        assert bad.status_code == 422
        bad = anon.c.put(token_path[:-2] + "AA", content=PDF, headers=pdf_h)
        assert bad.status_code == 403
        ok = anon.c.put(token_path, content=PDF, headers=pdf_h)
        assert ok.status_code == 200, ok.text
        fid = r.json()["file"]["id"]
        done = owner.post(f"{FILES}/{fid}/complete")
        assert done.status_code == 200 and done.json()["status"] == "ready", done.text
        url = owner.get(f"{FILES}/{fid}").json()["download_url"]
        dl = anon.c.get("/" + url.split("://", 1)[1].split("/", 1)[1])
        assert dl.status_code == 200 and dl.content == PDF
        assert dl.headers["content-disposition"].startswith("attachment;")
        # an upload token cannot be used to download, and keys cannot escape the folder
        assert anon.c.get(token_path).status_code == 403
        with pytest.raises(ValueError):
            local.path("../outside")
        # server-made files are never overwritten
        local.write("org/x/doc", b"a", "text/plain")
        with pytest.raises(FileExistsError):
            local.write("org/x/doc", b"b", "text/plain")
        local.delete("org/x/doc")
        assert local.stat("org/x/doc") is None
    finally:
        app.dependency_overrides.pop(get_blobstore, None)
