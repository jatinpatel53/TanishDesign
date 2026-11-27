"""Catalogue core: typed specs, duplicates, version workflow, separation of duties,
immutability, tenant boundaries and global records."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.catalogue.normalize import normalize_mpn, normalize_name
from app.catalogue.specs import missing_required, validate_spec
from tests.clients import Client, invite, join, org_id, signup

C = "/api/v1/catalogue"
MODULE_SPEC: dict[str, Any] = {
    "pmax_w": 550,
    "voc_v": 49.6,
    "isc_a": 13.9,
    "vmp_v": 41.8,
    "imp_a": 13.16,
    "max_system_voltage_v": 1500,
    "length_mm": 2278,
    "width_mm": 1134,
    "temp_coeff_pmax_pct_per_c": -0.35,
    "bifacial": False,
    "cell_technology": "mono_perc",
    "cell_count": 144,
}


# ---------------------------------------------------------------- pure functions
def test_normalizers() -> None:
    assert normalize_mpn("JKM-550M 72HL4/V") == normalize_mpn("jkm550m72hl4v") == "JKM550M72HL4V"
    assert normalize_name("Jinko  Solar Co., Ltd.") == "jinko solar co ltd"


def test_validate_spec_rules() -> None:
    clean, errors = validate_spec(
        "pv_module",
        {
            "pmax_w": 550,
            "voc_v": None,  # unknown: dropped, never stored as 0
            "cell_count": 144.0,
            "bifacial": True,
            "certifications": "  IEC 61215  ",
        },
    )
    assert errors == []
    assert clean == {
        "pmax_w": 550,
        "cell_count": 144,
        "bifacial": True,
        "certifications": "IEC 61215",
    }
    _, errors = validate_spec(
        "pv_module",
        {
            "pmax_w": "550",
            "cell_count": 1.5,
            "efficiency_pct": 140,
            "cell_technology": "magic",
            "bifacial": 1,
            "colour": "blue",
            "temp_coeff_pmax_pct_per_c": 0.3,
        },
    )
    joined = " | ".join(errors)
    for key in (
        "pmax_w",
        "cell_count",
        "efficiency_pct",
        "cell_technology",
        "bifacial",
        "colour",
        "temp_coeff_pmax_pct_per_c",
    ):
        assert key in joined
    assert "pmax_w" in missing_required("pv_module", {})
    assert missing_required("pv_module", MODULE_SPEC) == []


# ---------------------------------------------------------------- fixtures
@dataclass
class Team:
    owner: Client
    editor: Client
    approver: Client
    viewer: Client
    engineer: Client


@pytest.fixture
def team(new_client: Callable[[], Client]) -> Team:
    owner = signup(new_client, "owner@example.com", "Org A")
    return Team(
        owner=owner,
        editor=join(new_client, invite(owner, "ed@example.com", "catalogue_editor"), "Ed"),
        approver=join(new_client, invite(owner, "ap@example.com", "catalogue_approver"), "Ap"),
        viewer=join(new_client, invite(owner, "vi@example.com", "viewer"), "Vi"),
        engineer=join(new_client, invite(owner, "en@example.com", "engineer"), "En"),
    )


def make_manufacturer(cl: Client, name: str = "Jinko Solar") -> str:
    r = cl.post(f"{C}/manufacturers", {"name": name, "country_code": "CN"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def make_module(cl: Client, mid: str, mpn: str = "JKM550M-72HL4-V") -> dict[str, Any]:
    r = cl.post(
        f"{C}/products",
        {
            "category_code": "pv_module",
            "manufacturer_id": mid,
            "model": "Tiger Pro 550",
            "mpn": mpn,
        },
    )
    assert r.status_code == 201, r.text
    return dict(r.json())


def vurl(p: dict[str, Any], v: dict[str, Any] | None = None) -> str:
    v = v or p["versions"][0]
    return f"{C}/products/{p['id']}/versions/{v['id']}"


def ready_for_review(cl: Client, p: dict[str, Any]) -> dict[str, Any]:
    r = cl.patch(
        vurl(p), {"specification": MODULE_SPEC, "source_reference": "Datasheet rev 2024-03"}
    )
    assert r.status_code == 200, r.text
    r = cl.post(vurl(p) + "/submit")
    assert r.status_code == 200, r.text
    return dict(r.json())


def sql(db_url: str, stmt: str, **params: object) -> Any:
    eng = create_engine(db_url)
    try:
        with eng.begin() as c:
            res = c.execute(text(stmt), params)
            return res.scalar() if res.returns_rows else None
    finally:
        eng.dispose()


# ---------------------------------------------------------------- categories & manufacturers
@pytest.mark.db
def test_categories_carry_field_definitions(team: Team) -> None:
    cats = {c["code"]: c for c in team.viewer.get(f"{C}/categories").json()}
    assert {"pv_module", "string_inverter", "battery", "protection_device"} <= set(cats)
    pmax = next(f for f in cats["pv_module"]["fields"] if f["key"] == "pmax_w")
    assert pmax["required"] and pmax["unit"] == "W"


@pytest.mark.db
def test_manufacturers_are_private_per_organization(
    team: Team, new_client: Callable[[], Client]
) -> None:
    make_manufacturer(team.editor)
    r = team.editor.post(f"{C}/manufacturers", {"name": "jinko   SOLAR."})
    assert r.status_code == 409 and r.json()["code"] == "duplicate_manufacturer"
    b = signup(new_client, "b@example.com", "Org B")
    assert b.get(f"{C}/manufacturers").json() == []  # A's names are not visible
    assert b.post(f"{C}/manufacturers", {"name": "Jinko Solar"}).status_code == 201  # nor blocking
    assert team.viewer.post(f"{C}/manufacturers", {"name": "X"}).status_code == 403
    assert team.engineer.post(f"{C}/manufacturers", {"name": "X"}).status_code == 403


# ---------------------------------------------------------------- products
@pytest.mark.db
def test_create_product_and_duplicates(team: Team, new_client: Callable[[], Client]) -> None:
    mid = make_manufacturer(team.editor)
    p = make_module(team.editor, mid)
    assert p["scope"] == "organization" and p["lifecycle_status"] == "draft"
    assert [v["status"] for v in p["versions"]] == ["draft"]
    assert p["open_version"]["version_number"] == 1 and p["current_version"] is None

    r = team.editor.post(
        f"{C}/products",
        {
            "category_code": "pv_module",
            "manufacturer_id": mid,
            "model": "Other",
            "mpn": "jkm 550m72hl4v",
        },
    )
    assert r.status_code == 409 and r.json()["details"]["existing_product_id"] == p["id"]

    cases = [
        ({"category_code": "pv_module", "model": "X", "mpn": "ABC"}, 422),  # mpn without maker
        ({"category_code": "nope", "model": "X"}, 422),
        ({"category_code": "pv_module", "model": "X", "manufacturer_id": str(uuid.uuid4())}, 422),
        ({"category_code": "pv_module", "model": "X", "gtin": "12ab"}, 422),
        (
            {
                "category_code": "pv_module",
                "model": "X",
                "owner_organization_id": str(uuid.uuid4()),
            },
            422,
        ),
    ]
    for body, code in cases:
        assert team.editor.post(f"{C}/products", body).status_code == code, body
    assert (
        team.viewer.post(f"{C}/products", {"category_code": "pv_module", "model": "X"}).status_code
        == 403
    )

    # Another tenant may hold the same part number in its own catalogue.
    b = signup(new_client, "b@example.com", "Org B")
    make_module(b, make_manufacturer(b))


@pytest.mark.db
def test_spec_validation_errors_are_listed(team: Team) -> None:
    p = make_module(team.editor, make_manufacturer(team.editor))
    r = team.editor.patch(vurl(p), {"specification": {"pmax_w": -5, "colour": "x"}})
    assert r.status_code == 422 and r.json()["code"] == "invalid_specification"
    assert len(r.json()["details"]) == 2
    r = team.editor.patch(vurl(p), {"specification": {"pmax_w": 550, "voc_v": None}})
    assert r.json()["versions"][0]["specification"] == {"pmax_w": 550}
    assert "voc_v" in r.json()["versions"][0]["missing_required"]


# ---------------------------------------------------------------- workflow
@pytest.mark.db
def test_full_workflow_and_immutability(team: Team, clean_db: str) -> None:
    p = make_module(team.editor, make_manufacturer(team.editor))
    r = team.editor.post(vurl(p) + "/submit")
    assert r.status_code == 422 and r.json()["code"] == "specification_incomplete"
    team.editor.patch(vurl(p), {"specification": MODULE_SPEC})
    r = team.editor.post(vurl(p) + "/submit")
    assert r.status_code == 422 and r.json()["code"] == "source_required"

    p = ready_for_review(team.editor, p)
    assert p["versions"][0]["status"] == "in_review"
    assert team.editor.patch(vurl(p), {"source_reference": "x"}).status_code == 409
    assert team.editor.post(vurl(p) + "/approve", {}).status_code == 403  # editors cannot approve
    queue = team.approver.get(f"{C}/review-queue").json()
    assert [q["product"]["id"] for q in queue] == [p["id"]]
    assert team.viewer.get(f"{C}/review-queue").status_code == 403

    r = team.approver.post(vurl(p) + "/approve", {"note": "Checked against datasheet"})
    assert r.status_code == 200, r.text
    p = r.json()
    v1 = p["versions"][0]
    assert v1["status"] == "approved" and v1["approved_at"] and v1["effective_from"]
    assert p["lifecycle_status"] == "active" and p["current_version"]["id"] == v1["id"]
    assert team.approver.post(vurl(p) + "/approve", {}).status_code == 409
    assert team.editor.patch(vurl(p), {"specification": {}}).status_code == 409

    # The database refuses changes to approved data even if the API had a bug.
    with pytest.raises(DBAPIError):
        sql(
            clean_db,
            "UPDATE product_specification_versions SET specification = '{}' WHERE id = :id",
            id=v1["id"],
        )
    with pytest.raises(DBAPIError):
        sql(clean_db, "DELETE FROM product_specification_versions WHERE id = :id", id=v1["id"])

    actions = {
        e["action"]
        for e in team.owner.get("/api/v1/organization/audit-events?limit=200").json()["items"]
    }
    assert {
        "product.created",
        "spec_version.updated",
        "spec_version.submitted",
        "spec_version.approved",
        "catalogue.manufacturer_created",
    } <= actions


@pytest.mark.db
def test_separation_of_duties(team: Team, clean_db: str) -> None:
    p = make_module(team.editor, make_manufacturer(team.editor))
    # The owner may both edit and approve in general, but never their own work.
    team.owner.patch(vurl(p), {"specification": MODULE_SPEC, "source_reference": "Datasheet"})
    team.owner.post(vurl(p) + "/submit")
    r = team.owner.post(vurl(p) + "/approve", {})
    assert r.status_code == 403 and r.json()["code"] == "separation_of_duties"

    r = team.approver.post(vurl(p) + "/return", {})
    assert r.status_code == 422  # a note is required
    r = team.approver.post(vurl(p) + "/return", {"note": "Check Isc"})
    assert r.json()["versions"][0]["status"] == "draft"
    assert r.json()["versions"][0]["review_note"] == "Check Isc"
    team.editor.post(vurl(p) + "/submit")
    assert team.approver.post(vurl(p) + "/approve", {}).status_code == 200

    # Backstop: the database itself rejects a version approved by its own creator.
    creator = sql(
        clean_db,
        "SELECT created_by FROM product_specification_versions WHERE id = :id",
        id=p["versions"][0]["id"],
    )
    with pytest.raises(DBAPIError):
        sql(
            clean_db,
            "INSERT INTO product_specification_versions (product_id, version_number, status, "
            "created_by, approved_by, approved_at, source_reference) "
            "VALUES (:p, 99, 'retired', :u, :u, now(), 'x')",
            p=p["id"],
            u=str(creator),
        )


@pytest.mark.db
def test_new_version_replaces_approved(team: Team) -> None:
    p = make_module(team.editor, make_manufacturer(team.editor))
    ready_for_review(team.editor, p)
    team.approver.post(vurl(p) + "/approve", {})
    r = team.editor.post(f"{C}/products/{p['id']}/versions")
    assert r.status_code == 201
    p = r.json()
    v2 = p["versions"][0]
    assert v2["version_number"] == 2 and v2["status"] == "draft"
    assert v2["specification"] == MODULE_SPEC  # starts from the approved data
    assert team.editor.post(f"{C}/products/{p['id']}/versions").status_code == 409

    spec = {**MODULE_SPEC, "pmax_w": 555}
    team.editor.patch(vurl(p, v2), {"specification": spec})
    team.editor.post(vurl(p, v2) + "/submit")
    p = team.approver.post(vurl(p, v2) + "/approve", {}).json()
    by_num = {v["version_number"]: v for v in p["versions"]}
    assert by_num[2]["status"] == "approved" and by_num[1]["status"] == "retired"
    assert by_num[1]["effective_to"] is not None
    assert by_num[1]["specification"]["pmax_w"] == 550  # history kept as it was
    assert p["current_version"]["version_number"] == 2


@pytest.mark.db
def test_identity_locks_after_approval(team: Team) -> None:
    mid = make_manufacturer(team.editor)
    p = make_module(team.editor, mid)
    assert team.editor.patch(f"{C}/products/{p['id']}", {"mpn": "NEW-1"}).status_code == 200
    p = team.editor.get(f"{C}/products/{p['id']}").json()
    ready_for_review(team.editor, p)
    team.approver.post(vurl(p) + "/approve", {})
    r = team.editor.patch(f"{C}/products/{p['id']}", {"mpn": "NEW-2"})
    assert r.status_code == 409 and r.json()["code"] == "identity_locked"
    r = team.editor.patch(f"{C}/products/{p['id']}", {"sku": "SKU-1", "hsn_code": "85414300"})
    assert r.status_code == 200 and r.json()["sku"] == "SKU-1"
    other = make_module(team.editor, mid, "OTHER-1")
    r = team.editor.patch(f"{C}/products/{other['id']}", {"sku": "SKU-1"})
    assert r.status_code == 409 and r.json()["code"] == "duplicate_sku"


# ---------------------------------------------------------------- datasheets
@pytest.mark.db
def test_datasheet_must_be_own_ready_pdf(
    team: Team, new_client: Callable[[], Client], clean_db: str
) -> None:
    p = make_module(team.editor, make_manufacturer(team.editor))
    b = signup(new_client, "b@example.com", "Org B")

    def file_row(org: str, status: str = "ready", purpose: str = "datasheet") -> str:
        fid = str(uuid.uuid4())
        sql(
            clean_db,
            "INSERT INTO stored_files (id, organization_id, purpose, object_key, "
            "original_filename, content_type, size_bytes, status, verified_at, crc32c_base64) "
            "VALUES (:id, :org, :pu, :k, 'd.pdf', 'application/pdf', 10, :st, "
            "CASE WHEN :st = 'ready' THEN now() END, 'crc')",
            id=fid,
            org=org,
            pu=purpose,
            k=f"org/{org}/{purpose}/{fid}",
            st=status,
        )
        return fid

    a_org = org_id(team.owner)
    for bad in (
        file_row(org_id(b)),
        file_row(a_org, "pending"),
        file_row(a_org, purpose="product_image"),
    ):
        r = team.editor.patch(vurl(p), {"datasheet_file_id": bad})
        assert r.status_code == 422 and r.json()["code"] == "invalid_datasheet"
    good = file_row(a_org)
    r = team.editor.patch(vurl(p), {"datasheet_file_id": good})
    assert r.json()["versions"][0]["datasheet_file_id"] == good


# ---------------------------------------------------------------- tenancy and global records
@pytest.mark.db
def test_tenant_boundaries_and_global_records(
    team: Team, new_client: Callable[[], Client], clean_db: str
) -> None:
    p = make_module(team.editor, make_manufacturer(team.editor))
    b = signup(new_client, "b@example.com", "Org B")
    assert b.get(f"{C}/products/{p['id']}").status_code == 404
    assert b.patch(f"{C}/products/{p['id']}", {"model": "Hacked"}).status_code == 404
    assert b.post(f"{C}/products/{p['id']}/versions").status_code == 404
    assert b.patch(vurl(p), {"specification": {}}).status_code == 404
    assert b.get(f"{C}/products").json()["items"] == []

    # A global record (platform catalogue): visible to every tenant once approved, never editable.
    gm = sql(
        clean_db,
        "INSERT INTO manufacturers (name, normalized_name) VALUES ('Global Maker', "
        "'global maker') RETURNING id",
    )
    cat = sql(clean_db, "SELECT id FROM product_categories WHERE code = 'pv_module'")
    gp = sql(
        clean_db,
        "INSERT INTO products (manufacturer_id, category_id, model, lifecycle_status) "
        "VALUES (:m, :c, 'Global 600', 'active') RETURNING id",
        m=gm,
        c=cat,
    )
    hidden = sql(
        clean_db,
        "INSERT INTO products (manufacturer_id, category_id, model) "
        "VALUES (:m, :c, 'Global draft') RETURNING id",
        m=gm,
        c=cat,
    )
    for cl in (team.viewer, b):
        ids = {i["id"] for i in cl.get(f"{C}/products?scope=global").json()["items"]}
        assert ids == {str(gp)}
        assert cl.get(f"{C}/products/{hidden}").status_code == 404
    r = team.editor.patch(f"{C}/products/{gp}", {"model": "Mine now"})
    assert r.status_code == 403 and r.json()["code"] == "global_read_only"
    assert team.editor.post(f"{C}/products/{gp}/versions").status_code == 403
    assert any(m["scope"] == "global" for m in b.get(f"{C}/manufacturers").json())
    # A tenant cannot shadow a global manufacturer with the same name.
    assert b.post(f"{C}/manufacturers", {"name": "Global  Maker"}).status_code == 409


@pytest.mark.db
def test_list_search_filters_and_pages(team: Team) -> None:
    mid = make_manufacturer(team.editor)
    other = make_manufacturer(team.editor, "Waaree")
    for i in range(4):
        make_module(team.editor, mid, f"JKM-55{i}M")
    team.editor.post(
        f"{C}/products", {"category_code": "battery", "manufacturer_id": other, "model": "LFP 5"}
    )
    lst = lambda q: team.viewer.get(f"{C}/products?{q}").json()  # noqa: E731
    assert len(lst("")["items"]) == 5
    assert len(lst("q=jkm 552")["items"]) == 1  # part number search ignores spaces and dashes
    assert len(lst("q=waaree")["items"]) == 1
    assert len(lst("category=battery")["items"]) == 1
    assert len(lst(f"manufacturer_id={mid}")["items"]) == 4
    assert len(lst("q=100%25")["items"]) == 0  # wildcards are literal
    seen: list[str] = []
    cursor = ""
    while True:
        page = lst(f"limit=2{'&cursor=' + cursor if cursor else ''}")
        seen += [i["id"] for i in page["items"]]
        if not page["next_cursor"]:
            break
        cursor = page["next_cursor"]
    assert len(seen) == len(set(seen)) == 5
