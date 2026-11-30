"""Documents: made only from released BOMs, stored privately under a new key every time, served by
signed URL, never changed or deleted, and unaffected by later catalogue, price or branding changes.
Branding: managers set it, the logo must be an uploaded image of this organization."""

import io
from collections.abc import Callable, Iterator

import pytest
from openpyxl import load_workbook
from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.main import app
from app.storage.blobstore import get_blobstore
from tests.clients import Client, invite, join, signup
from tests.fake_blobstore import MemoryBlobStore
from tests.test_boms import _create, _ready

P = "/api/v1/projects"
S = "/api/v1/sourcing"
B = "/api/v1/organization/branding"
FILES = "/api/v1/organization/files"


@pytest.fixture
def store() -> Iterator[MemoryBlobStore]:
    mem = MemoryBlobStore()
    app.dependency_overrides[get_blobstore] = lambda: mem
    yield mem
    app.dependency_overrides.pop(get_blobstore, None)


def _released(new_client: Callable[[], Client]) -> dict:
    s = _ready(new_client)
    a, p = s["owner"], s["project"]
    bom = _create(a, p)
    bom = a.post(
        f"{P}/{p['id']}/boms/{bom['id']}/tax",
        {"lock_version": bom["lock_version"], "tax_rate_percent": "12"},
    ).json()
    s["draft"] = bom
    r = a.post(f"{P}/{p['id']}/boms/{bom['id']}/release", {"lock_version": bom["lock_version"]})
    assert r.status_code == 200, r.text
    s["bom"] = r.json()
    return s


def _logo(a: Client, store: MemoryBlobStore) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (60, 30), (15, 118, 110)).save(buf, "PNG")
    data = buf.getvalue()
    r = a.post(
        FILES,
        {
            "purpose": "branding_logo",
            "filename": "logo.png",
            "content_type": "image/png",
            "size_bytes": len(data),
        },
    )
    assert r.status_code == 201, r.text
    fid = r.json()["file"]["id"]
    org = a.me()["active_organization_id"]
    store.put(f"org/{org}/branding_logo/{fid}", data, "image/png")
    assert a.post(f"{FILES}/{fid}/complete").status_code == 200
    return fid


@pytest.mark.db
def test_documents_from_released_bom(
    new_client: Callable[[], Client], store: MemoryBlobStore, clean_db: str
) -> None:
    s = _released(new_client)
    a, p, bom = s["owner"], s["project"], s["bom"]
    fid = _logo(a, store)
    r = a.c.put(
        B,
        json={
            "display_name": "Sunrise Solar EPC",
            "primary_color": "#1D4ED8",
            "contact_phone": "+91 98765 43210",
            "address": "Pune, Maharashtra",
            "logo_file_id": fid,
        },
        headers=a._h(),
    )
    assert r.status_code == 200, r.text
    assert r.json()["logo_url"].startswith("memory://download/")
    url = f"{P}/{p['id']}/boms/{bom['id']}/documents"
    docs = {}
    for kind in ("proposal_pdf", "bom_pdf", "bom_xlsx"):
        r = a.post(url, {"kind": kind})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["status"] == "ready" and d["size_bytes"] > 1000 and len(d["sha256"]) == 64
        docs[kind] = d
    assert docs["proposal_pdf"]["filename"] == "PRJ-0001-R1-Proposal-1.pdf"
    org = a.me()["active_organization_id"]
    pdf = store.objects[f"org/{org}/documents/{docs['proposal_pdf']['id']}"][0]
    assert pdf.startswith(b"%PDF")
    xlsx = store.objects[f"org/{org}/documents/{docs['bom_xlsx']['id']}"]
    wb = load_workbook(io.BytesIO(xlsx[0]))
    rows = list(wb["BOM"].iter_rows(values_only=True))
    assert rows[1][1] == "PV module" and rows[1][5] == 16 and float(rows[-1][17]) == 259704.0
    assert wb["Info"]["B1"].value == "Sunrise Solar EPC"
    # Download is a signed URL; viewers can download, other organizations cannot.
    dl = a.get(f"{P}/{p['id']}/documents/{docs['bom_pdf']['id']}/download").json()
    assert dl["url"].startswith("memory://download/") and dl["filename"].endswith(".pdf")
    viewer = join(new_client, invite(a, "v@example.com", "viewer"), "Viewer")
    assert viewer.get(f"{P}/{p['id']}/documents").status_code == 200
    assert viewer.post(url, {"kind": "bom_pdf"}).status_code == 403
    b = signup(new_client, "b@example.com", "Org B")
    assert b.get(f"{P}/{p['id']}/documents/{docs['bom_pdf']['id']}/download").status_code == 404
    # Only managers set branding, and only with their own uploaded logo.
    assert viewer.c.put(B, json={}, headers=viewer._h()).status_code == 403
    r = b.c.put(B, json={"logo_file_id": fid}, headers=b._h())
    assert r.status_code == 422 and r.json()["code"] == "invalid_logo"

    # Later changes: new price, new branding. The stored files are untouched and a new document
    # made from the same released BOM shows the same lines and totals.
    a.post(f"{S}/offers/{s['mod_offer2']['id']}/replace", {"unit_price": "1", "source": "x"})
    a.c.put(B, json={"display_name": "Renamed"}, headers=a._h())
    before = dict(store.objects)
    again = a.post(url, {"kind": "bom_xlsx"}).json()
    assert all(store.objects[k] == v for k, v in before.items())
    new = load_workbook(io.BytesIO(store.objects[f"org/{org}/documents/{again['id']}"][0]))
    assert list(new["BOM"].iter_rows(values_only=True)) == rows
    lst = a.get(f"{P}/{p['id']}/documents").json()
    assert len(lst) == 4 and lst[0]["id"] == again["id"]
    # Documents cannot be changed or deleted in the database.
    eng = create_engine(clean_db)
    try:
        with eng.connect() as conn:
            for sql in ("UPDATE documents SET filename = 'x'", "DELETE FROM documents"):
                with pytest.raises(DBAPIError):
                    conn.execute(text(sql))
                conn.rollback()
    finally:
        eng.dispose()


@pytest.mark.db
def test_no_documents_from_draft(new_client: Callable[[], Client], store: MemoryBlobStore) -> None:
    s = _ready(new_client)
    a, p = s["owner"], s["project"]
    bom = _create(a, p)
    r = a.post(f"{P}/{p['id']}/boms/{bom['id']}/documents", {"kind": "proposal_pdf"})
    assert r.status_code == 409 and r.json()["code"] == "bom_not_released"
    assert a.get(B).json()["display_name"] is None
