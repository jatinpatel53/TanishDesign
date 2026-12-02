"""Catalogue import (preview, row checks, duplicates, atomic publish), CSV export with formula
protection, and the cleanup job for stale uploads and imports."""

import csv
import io
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import openpyxl
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.auth.sessions import now
from app.exports.csvfile import safe_cell, to_csv
from app.imports.parsing import ImportFileError, read_csv, read_xlsx
from app.jobs.cleanup import run_cleanup
from app.main import app
from app.storage.blobstore import get_blobstore
from tests.clients import Client, invite, join, signup
from tests.fake_blobstore import MemoryBlobStore
from tests.test_catalogue import sql

C = "/api/v1/catalogue"
FILES = "/api/v1/organization/files"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

GOOD = """category,manufacturer,model,mpn,sku,source_reference,pmax_w,voc_v,bifacial,cell_technology
pv_module,Waaree,WS-540,WS540,,Datasheet rev A,540,49.5,yes,TOPCon
pv_module,New Maker Pvt Ltd,NM-600,NM 600,SKU-9,,600,,no,
pv_module,Waaree,WS-545 again,ws-545,,,545,,,
pv_module,waaree,WS-545 dup,WS545,,,545,,,
pv_module,Waaree,,X1,,,abc,,maybe,
string_inverter,Waaree,Bad field,INV1,,,540,,,
"""


@pytest.fixture
def store() -> Iterator[MemoryBlobStore]:
    mem = MemoryBlobStore()
    app.dependency_overrides[get_blobstore] = lambda: mem
    yield mem
    app.dependency_overrides.pop(get_blobstore, None)


@dataclass
class Team:
    owner: Client
    editor: Client
    engineer: Client
    existing_id: str


@pytest.fixture
def team(new_client: Callable[[], Client], store: MemoryBlobStore) -> Team:
    owner = signup(new_client, "owner@example.com", "Sun Traders")
    editor = join(new_client, invite(owner, "ed@example.com", "catalogue_editor"), "Ed")
    eng = join(new_client, invite(owner, "eng@example.com", "engineer"), "Eng")
    m = owner.post(f"{C}/manufacturers", {"name": "Waaree"}).json()
    p = owner.post(
        f"{C}/products",
        {
            "category_code": "pv_module",
            "manufacturer_id": m["id"],
            "model": "WS-540",
            "mpn": "WS540",
        },
    ).json()
    return Team(owner, editor, eng, p["id"])


def upload(cl: Client, store: MemoryBlobStore, data: bytes, ctype: str = "text/csv") -> str:
    r = cl.post(
        FILES,
        {
            "purpose": "catalogue_import",
            "filename": "products.csv",
            "content_type": ctype,
            "size_bytes": len(data),
        },
    )
    assert r.status_code == 201, r.text
    fid = r.json()["file"]["id"]
    store.put(f"org/{cl.me()['active_organization_id']}/catalogue_import/{fid}", data, ctype)
    done = cl.post(f"{FILES}/{fid}/complete")
    assert done.status_code == 200, done.text
    return str(fid)


def rows(cl: Client, job_id: str, status: str | None = None) -> list[dict[str, Any]]:
    q = f"?status={status}" if status else ""
    r = cl.get(f"{C}/imports/{job_id}/rows{q}")
    assert r.status_code == 200, r.text
    return list(r.json()["items"])


def parse_csv(text: str) -> list[list[str]]:
    assert text.startswith("﻿")
    return list(csv.reader(io.StringIO(text[1:])))


# ---------------------------------------------------------------- pure helpers
def test_csv_reader_handles_bom_semicolons_and_blank_rows() -> None:
    headers, data = read_csv(b"\xef\xbb\xbfCategory;Model;Pmax W\npv_module;X1;550\n;;\n")
    assert headers == ["category", "model", "pmax_w"]
    assert data == [(2, {"category": "pv_module", "model": "X1", "pmax_w": "550"})]
    for bad, msg in [
        (b"", "empty"),
        (b"a,A\n1,2\n", "more than once"),
        (b"a,b\n1,2,3\n", "more values"),
        (b"\xff\xfe\x00", "UTF-8"),
        (b"a\n" + b"x\n" * 5001, "more than 5000 rows"),
    ]:
        with pytest.raises(ImportFileError, match=msg):
            read_csv(bad)


def test_xlsx_reader_keeps_row_numbers_and_number_text() -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["category", "model", "pmax_w", "voc_v"])
    ws.append(["pv_module", "A", 540, 49.5])
    ws.append([None, None, None, None])
    ws.append(["pv_module", "B", 545.0, None])
    buf = io.BytesIO()
    wb.save(buf)
    headers, data = read_xlsx(buf.getvalue())
    assert headers == ["category", "model", "pmax_w", "voc_v"]
    assert data[0] == (2, {"category": "pv_module", "model": "A", "pmax_w": "540", "voc_v": "49.5"})
    assert data[1][0] == 4 and data[1][1]["pmax_w"] == "545"
    with pytest.raises(ImportFileError, match="could not be opened"):
        read_xlsx(b"PK\x03\x04 not really a zip")


def test_export_cells_cannot_become_formulas() -> None:
    for evil in ["=1+1", "+1", "-2+3", "@SUM(A1)", "\t=x", "  =cmd", "＝x"]:
        assert str(safe_cell(evil)).startswith("'"), evil
    assert safe_cell(-0.35) == -0.35  # real numbers stay numbers
    assert safe_cell("WS-540") == "WS-540"
    assert safe_cell(None) == "" and safe_cell(True) == "yes"
    assert to_csv(["a"], [["=HYPERLINK(1)"]]) == "a\r\n'=HYPERLINK(1)\r\n"


# ---------------------------------------------------------------- import flow
@pytest.mark.db
def test_preview_checks_rows_and_finds_duplicates(team: Team, store: MemoryBlobStore) -> None:
    fid = upload(team.editor, store, GOOD.encode())
    r = team.editor.post(f"{C}/imports", {"file_id": fid})
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "previewed"
    assert len(job["file_sha256"]) == 64 and job["filename"] == "products.csv"
    assert (job["total_rows"], job["valid_rows"], job["error_rows"], job["duplicate_rows"]) == (
        6,
        2,
        2,
        2,
    )

    by_row = {x["row_number"]: x for x in rows(team.editor, job["id"])}
    assert by_row[2]["status"] == "duplicate"
    assert by_row[2]["duplicate_of_product_id"] == team.existing_id
    assert by_row[3]["status"] == "valid" and by_row[3]["new_manufacturer"] is True
    assert by_row[4]["status"] == "valid" and by_row[4]["spec_fields"] == 1
    assert by_row[5]["status"] == "duplicate" and by_row[5]["duplicate_of_row"] == 4
    errs = " | ".join(by_row[6]["errors"])
    assert "model: required" in errs and "pmax_w" in errs and "bifacial: use yes or no" in errs
    assert by_row[7]["errors"] == ["pmax_w: not a field for string_inverter"]
    assert [x["row_number"] for x in rows(team.editor, job["id"], "error")] == [6, 7]

    # Nothing reached the catalogue yet.
    listed = team.editor.get(f"{C}/products?scope=organization").json()["items"]
    assert len(listed) == 1

    # One import per file: asking again returns the same import.
    again = team.editor.post(f"{C}/imports", {"file_id": fid})
    assert again.status_code == 200 and again.json()["id"] == job["id"]


@pytest.mark.db
def test_publish_creates_drafts_in_one_go(
    team: Team, store: MemoryBlobStore, clean_db: str
) -> None:
    fid = upload(team.editor, store, GOOD.encode())
    job = team.editor.post(f"{C}/imports", {"file_id": fid}).json()

    # A product added after the preview is still caught as a duplicate at publish.
    m = team.owner.get(f"{C}/manufacturers?q=Waaree").json()[0]
    r = team.owner.post(
        f"{C}/products",
        {"category_code": "pv_module", "manufacturer_id": m["id"], "model": "x", "mpn": "WS-545"},
    )
    assert r.status_code == 201

    pub = team.editor.post(f"{C}/imports/{job['id']}/publish")
    assert pub.status_code == 200, pub.text
    done = pub.json()
    assert done["status"] == "published"
    assert (done["created_rows"], done["duplicate_rows"], done["error_rows"]) == (1, 3, 2)

    created = rows(team.editor, job["id"], "created")
    assert [x["row_number"] for x in created] == [3]
    detail = team.editor.get(f"{C}/products/{created[0]['product_id']}").json()
    assert detail["manufacturer"]["name"] == "New Maker Pvt Ltd"
    assert detail["mpn"] == "NM 600" and detail["sku"] == "SKU-9"
    assert detail["lifecycle_status"] == "draft"
    v = detail["versions"][0]
    assert v["status"] == "draft" and v["specification"] == {"pmax_w": 600, "bifacial": False}

    # Publishing twice is harmless; a published import cannot be cancelled.
    assert team.editor.post(f"{C}/imports/{job['id']}/publish").json()["created_rows"] == 1
    assert team.editor.post(f"{C}/imports/{job['id']}/cancel").status_code == 409
    n = sql(clean_db, "SELECT count(*) FROM audit_events WHERE action = 'import.published'")
    assert n == 1


@pytest.mark.db
def test_bad_file_fails_and_cancel(team: Team, store: MemoryBlobStore) -> None:
    fid = upload(team.editor, store, b"category,model,wattage\npv_module,A,5\n")
    job = team.editor.post(f"{C}/imports", {"file_id": fid}).json()
    assert job["status"] == "failed" and "Unknown column(s): wattage" in job["error"]
    assert team.editor.post(f"{C}/imports/{job['id']}/publish").status_code == 409

    fid2 = upload(team.editor, store, b"category,model\npv_module,Only errors\nnope,X\n")
    job2 = team.editor.post(f"{C}/imports", {"file_id": fid2}).json()
    assert job2["valid_rows"] == 1
    assert team.editor.post(f"{C}/imports/{job2['id']}/cancel").json()["status"] == "cancelled"
    assert team.editor.post(f"{C}/imports/{job2['id']}/publish").status_code == 409

    fid3 = upload(team.editor, store, b"category,model\nnope,X\n")
    job3 = team.editor.post(f"{C}/imports", {"file_id": fid3}).json()
    r = team.editor.post(f"{C}/imports/{job3['id']}/publish")
    assert r.status_code == 409 and r.json()["code"] == "nothing_to_publish"

    listed = team.editor.get(f"{C}/imports").json()["items"]
    assert [j["id"] for j in listed] == [job3["id"], job2["id"], job["id"]]


@pytest.mark.db
def test_xlsx_import(team: Team, store: MemoryBlobStore) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Category", "Manufacturer", "Model", "MPN", "Pmax W"])
    ws.append(["pv_module", "Adani", "ASP-550", "ASP550", 550])
    buf = io.BytesIO()
    wb.save(buf)
    fid = upload(team.editor, store, buf.getvalue(), XLSX)
    job = team.editor.post(f"{C}/imports", {"file_id": fid}).json()
    assert job["status"] == "previewed" and job["valid_rows"] == 1, job
    assert team.editor.post(f"{C}/imports/{job['id']}/publish").json()["created_rows"] == 1


@pytest.mark.db
def test_import_roles_and_tenants(
    team: Team, store: MemoryBlobStore, new_client: Callable[[], Client]
) -> None:
    fid = upload(team.editor, store, GOOD.encode())
    assert team.engineer.post(f"{C}/imports", {"file_id": fid}).status_code == 403
    job = team.editor.post(f"{C}/imports", {"file_id": fid}).json()
    assert team.engineer.get(f"{C}/imports/{job['id']}").status_code == 403

    other = signup(new_client, "other@example.com", "Other Co")
    assert other.get(f"{C}/imports/{job['id']}").status_code == 404
    assert other.post(f"{C}/imports/{job['id']}/publish").status_code == 404
    r = other.post(f"{C}/imports", {"file_id": fid})
    assert r.status_code == 422 and r.json()["code"] == "invalid_file"


# ---------------------------------------------------------------- templates and export
@pytest.mark.db
def test_template_and_catalogue_export(team: Team, clean_db: str) -> None:
    t = team.engineer.get(f"{C}/imports/template.csv?category=pv_module")
    assert t.status_code == 200 and "attachment" in t.headers["content-disposition"]
    head = parse_csv(t.text)[0]
    assert head[:3] == ["category", "manufacturer", "model"] and "pmax_w" in head
    assert team.engineer.get(f"{C}/imports/template.csv?category=nope").status_code == 422

    m = team.owner.get(f"{C}/manufacturers?q=Waaree").json()[0]
    team.owner.post(
        f"{C}/products",
        {"category_code": "pv_module", "manufacturer_id": m["id"], "model": "=HYPERLINK(1)"},
    )
    r = team.engineer.get(f"{C}/export.csv?category=pv_module")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    table = parse_csv(r.text)
    assert table[0][:9] == [
        "category",
        "manufacturer",
        "model",
        "mpn",
        "sku",
        "gtin",
        "hsn_code",
        "country_of_origin",
        "source_reference",
    ]
    models = sorted(row[2] for row in table[1:])
    assert models == ["'=HYPERLINK(1)", "WS-540"]
    n = sql(clean_db, "SELECT count(*) FROM audit_events WHERE action = 'catalogue.exported'")
    assert n == 1


@pytest.mark.db
def test_price_export_is_private(
    team: Team, new_client: Callable[[], Client], clean_db: str
) -> None:
    s = team.owner.post("/api/v1/sourcing/suppliers", {"name": "-Evil Supplier"}).json()
    r = team.owner.post(
        "/api/v1/sourcing/offers",
        {
            "supplier_id": s["id"],
            "product_id": team.existing_id,
            "region_code": "IN-GJ",
            "currency_code": "INR",
            "unit_price": "11250.50",
            "source": "Quote Q-1",
        },
    )
    assert r.status_code == 201, r.text
    e = team.engineer.get("/api/v1/sourcing/offers/export.csv")
    assert e.status_code == 200, e.text
    table = parse_csv(e.text)
    assert table[0][0] == "supplier" and table[1][0] == "'-Evil Supplier"
    assert table[1][7] == "11250.5" and table[1][14] == "current"

    other = signup(new_client, "other@example.com", "Other Co")
    assert len(parse_csv(other.get("/api/v1/sourcing/offers/export.csv").text)) == 1
    n = sql(clean_db, "SELECT count(*) FROM audit_events WHERE action = 'offers.exported'")
    assert n == 2


# ---------------------------------------------------------------- cleanup job
@pytest.mark.db
def test_cleanup_expires_stale_uploads_and_imports(
    team: Team, store: MemoryBlobStore, clean_db: str
) -> None:
    started = team.editor.post(
        FILES,
        {
            "purpose": "catalogue_import",
            "filename": "late.csv",
            "content_type": "text/csv",
            "size_bytes": 10,
        },
    ).json()["file"]
    stale_key = f"org/{team.editor.me()['active_organization_id']}/catalogue_import/{started['id']}"
    store.put(stale_key, b"category,m", "text/csv")
    sql(
        clean_db,
        "UPDATE stored_files SET created_at = now() - interval '2 days' WHERE id = :id",
        id=started["id"],
    )
    fresh = team.editor.post(
        FILES,
        {
            "purpose": "catalogue_import",
            "filename": "now.csv",
            "content_type": "text/csv",
            "size_bytes": 10,
        },
    ).json()["file"]

    fid = upload(team.editor, store, GOOD.encode())
    job = team.editor.post(f"{C}/imports", {"file_id": fid}).json()
    sql(
        clean_db,
        "UPDATE catalogue_import_jobs SET created_at = now() - interval '8 days' WHERE id = :id",
        id=job["id"],
    )

    eng = create_engine(clean_db)
    try:
        with Session(eng) as db:
            result = run_cleanup(db, store, now() + timedelta(seconds=1))
    finally:
        eng.dispose()
    assert result == {
        "uploads_expired": 1,
        "imports_expired": 1,
        "staging_rows_deleted": 6,
        "sessions_deleted": 0,  # every sign-in in this test is fresh
        "login_attempts_deleted": 0,
    }
    assert stale_key not in store.objects
    st = sql(clean_db, "SELECT status FROM stored_files WHERE id = :id", id=started["id"])
    assert st == "expired"
    assert sql(clean_db, "SELECT status FROM stored_files WHERE id = :id", id=fresh["id"]) == (
        "pending"
    )
    r = team.editor.post(f"{FILES}/{started['id']}/complete")
    assert r.status_code == 422 and r.json()["code"] == "upload_expired"
    assert team.editor.get(f"{C}/imports/{job['id']}").json()["status"] == "expired"
    assert team.editor.post(f"{C}/imports/{job['id']}/publish").status_code == 409
