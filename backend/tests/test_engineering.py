"""String check API: runs use approved datasheets, missing data gives incomplete, runs are
append-only records, roles and tenant isolation."""

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from tests.clients import Client, invite, join, signup
from tests.test_catalogue import MODULE_SPEC
from tests.test_design import MODULE, _project, _roof

P = "/api/v1/projects"
C = "/api/v1/catalogue"

FULL_MODULE = MODULE_SPEC | {
    "temp_coeff_voc_pct_per_c": -0.28,
    "temp_coeff_isc_pct_per_c": 0.048,
}
INVERTER_SPEC: dict[str, Any] = {
    "max_dc_voltage_v": 1100,
    "mppt_voltage_min_v": 200,
    "mppt_voltage_max_v": 1000,
    "mppt_count": 2,
    "strings_per_mppt": 2,
    "max_input_current_per_mppt_a": 26,
    "max_short_circuit_current_per_mppt_a": 32,
    "rated_ac_power_kw": 10,
    "ac_voltage_v": 415,
    "ac_phases": "three",
}
COND = {"min_cell_temp_c": "5", "max_cell_temp_c": "70"}


def _product(
    owner: Client, approver: Client | None, category: str, model: str, spec: dict[str, Any]
) -> tuple[str, str]:
    mfr = owner.post(f"{C}/manufacturers", {"name": f"Maker {model}"}).json()["id"]
    prod = owner.post(
        f"{C}/products", {"category_code": category, "manufacturer_id": mfr, "model": model}
    ).json()
    v = prod["versions"][0]
    vurl = f"{C}/products/{prod['id']}/versions/{v['id']}"
    r = owner.patch(vurl, {"specification": spec, "source_reference": "Datasheet"})
    assert r.status_code == 200, r.text
    if approver is not None:
        assert owner.post(vurl + "/submit").status_code == 200
        assert approver.post(vurl + "/approve", {}).status_code == 200
    return prod["id"], v["id"]


def _setup(new_client: Callable[[], Client], module_spec: dict[str, Any] = FULL_MODULE) -> dict:
    owner = signup(new_client, "a@example.com", "Org A")
    approver = join(new_client, invite(owner, "ap@example.com", "catalogue_approver"), "Ap")
    mod = _product(owner, approver, "pv_module", "Tiger 550", module_spec)
    inv = _product(owner, approver, "string_inverter", "Inv 10", INVERTER_SPEC)
    p = _project(owner)
    design = {
        "module": {**MODULE, "product_id": mod[0], "spec_version_id": mod[1]},
        "roofs": [
            _roof(
                modules=[[0.5 + 1.154 * i, 0.5] for i in range(8)]
                + [[0.5 + 1.154 * i, 2.9] for i in range(8)]
            )
        ],
    }
    r = owner.c.put(
        f"{P}/{p['id']}/revisions/1/design",
        json={"lock_version": 1, "design": design},
        headers=owner._h(),
    )
    assert r.status_code == 200, r.text
    return {"owner": owner, "approver": approver, "project": p, "inv": inv, "mod": mod}


def _body(inv: tuple[str, str], **extra: Any) -> dict:
    return {
        "inverter_product_id": inv[0],
        "inverter_spec_version_id": inv[1],
        "mppts": [{"mppt": 1, "modules_per_string": 16, "strings": 1}],
        "conditions": COND,
        **extra,
    }


@pytest.mark.db
def test_string_check_run_list_and_get(new_client: Callable[[], Client]) -> None:
    s = _setup(new_client)
    a, p = s["owner"], s["project"]
    url = f"{P}/{p['id']}/revisions/1/string-checks"
    r = a.post(url, _body(s["inv"]))
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "pass", run["findings"]
    assert run["ruleset_id"] == "TSDC-GT-STRING" and run["engine_version"] == "0.1.0"
    assert run["outputs"]["modules_connected"] == 16
    assert run["input_snapshot"]["module"]["voc_v"] == "49.6"
    assert run["inverter_name"] and run["created_by_name"] == "a"
    assert all(f["trace"] for f in run["findings"])
    # Too many modules for the inverter voltage: fail, with the reason.
    bad = _body(s["inv"], mppts=[{"mppt": 1, "modules_per_string": 22, "strings": 1}])
    r = a.post(url, bad)
    assert r.status_code == 201 and r.json()["status"] == "fail"
    assert "VOC-INV" in {f["rule_id"] for f in r.json()["findings"] if f["severity"] == "fail"}
    runs = a.get(f"{P}/{p['id']}/string-checks").json()
    assert [x["status"] for x in runs] == ["fail", "pass"]
    one = a.get(f"{P}/{p['id']}/string-checks/{run['id']}").json()
    assert one["findings"] == run["findings"] and one["request"]["conditions"] == COND | {
        "note": None
    }
    audit = a.get("/api/v1/organization/audit-events").json()
    items = audit["items"] if isinstance(audit, dict) else audit
    assert any(e["action"] == "engineering.string_check_run" for e in items)


@pytest.mark.db
def test_missing_temperatures_or_data_is_incomplete(new_client: Callable[[], Client]) -> None:
    s = _setup(new_client, MODULE_SPEC)  # no Voc or Isc temperature coefficients
    a, p = s["owner"], s["project"]
    url = f"{P}/{p['id']}/revisions/1/string-checks"
    r = a.post(url, _body(s["inv"]))
    assert r.status_code == 201 and r.json()["status"] == "incomplete"
    assert "DATA-MODULE" in {f["rule_id"] for f in r.json()["findings"]}
    # Temperatures are never defaulted: they must be sent, and unknown (null) is incomplete.
    assert a.post(url, _body(s["inv"], conditions={})).status_code == 422
    unknown = {"min_cell_temp_c": None, "max_cell_temp_c": None}
    r = a.post(url, _body(s["inv"], conditions=unknown))
    assert r.status_code == 201 and r.json()["status"] == "incomplete"
    assert "DATA-SITE" in {f["rule_id"] for f in r.json()["findings"]}
    r = a.post(url, _body(s["inv"], method="iec_62548_full"))
    assert r.status_code == 201 and r.json()["status"] == "unsupported"


@pytest.mark.db
def test_generic_module_and_bad_products(new_client: Callable[[], Client]) -> None:
    s = _setup(new_client)
    a, p = s["owner"], s["project"]
    url = f"{P}/{p['id']}/revisions/1/string-checks"
    # An unapproved inverter datasheet cannot be used.
    draft = _product(a, None, "string_inverter", "Draft Inv", INVERTER_SPEC)
    r = a.post(url, _body(draft))
    assert r.status_code == 422, r.text
    # A module is not an inverter.
    r = a.post(url, _body(s["mod"]))
    assert r.status_code == 422 and r.json()["code"] == "not_an_inverter"
    # Extra fields are refused.
    r = a.post(url, _body(s["inv"], surprise=1))
    assert r.status_code == 422
    # A generic module has no electrical data: incomplete, never pass.
    rev = a.get(f"{P}/{p['id']}/revisions/1/design").json()
    r = a.c.put(
        f"{P}/{p['id']}/revisions/1/design",
        json={"lock_version": rev["lock_version"], "design": {**rev["design"], "module": MODULE}},
        headers=a._h(),
    )
    assert r.status_code == 200, r.text
    r = a.post(url, _body(s["inv"]))
    assert r.status_code == 201 and r.json()["status"] == "incomplete"
    # No module chosen at all.
    p2 = _project(a)
    r = a.post(f"{P}/{p2['id']}/revisions/1/string-checks", _body(s["inv"]))
    assert r.status_code == 422 and r.json()["code"] == "module_missing"


@pytest.mark.db
def test_roles_and_tenant_isolation(new_client: Callable[[], Client], clean_db: str) -> None:
    s = _setup(new_client)
    a, p = s["owner"], s["project"]
    url = f"{P}/{p['id']}/revisions/1/string-checks"
    run = a.post(url, _body(s["inv"])).json()
    viewer = join(new_client, invite(a, "v@example.com", "viewer"), "Viewer")
    assert viewer.get(f"{P}/{p['id']}/string-checks").status_code == 200
    assert viewer.post(url, _body(s["inv"])).status_code == 403
    b = signup(new_client, "b@example.com", "Org B")
    assert b.get(f"{P}/{p['id']}/string-checks").status_code == 404
    assert b.get(f"{P}/{p['id']}/string-checks/{run['id']}").status_code == 404
    assert b.post(url, _body(s["inv"])).status_code == 404
    # Org B cannot use Org A's private inverter on its own project.
    pb = _project(b)
    r = b.post(f"{P}/{pb['id']}/revisions/1/string-checks", _body(s["inv"]))
    assert r.status_code == 422
    # Recorded runs cannot be changed or deleted.
    eng = create_engine(clean_db)
    with eng.connect() as conn:
        for sql in (
            "UPDATE calculation_runs SET status = 'pass'",
            "DELETE FROM calculation_runs",
        ):
            with pytest.raises(DBAPIError):
                conn.execute(text(sql))
            conn.rollback()
    eng.dispose()


@pytest.mark.db
def test_batch_rerun(new_client: Callable[[], Client], clean_db: str) -> None:
    import uuid

    from sqlalchemy.orm import Session

    from app.engineering.batch import main, rerun_string_checks

    s = _setup(new_client)
    a, p = s["owner"], s["project"]
    url = f"{P}/{p['id']}/revisions/1/string-checks"
    a.post(url, _body(s["inv"], mppts=[{"mppt": 1, "modules_per_string": 22, "strings": 1}]))
    newest = a.post(url, _body(s["inv"])).json()
    assert newest["status"] == "pass"
    b = signup(new_client, "b@example.com", "Org B")
    org_a = a.get("/api/v1/auth/me").json()["active_organization_id"]
    org_b = b.get("/api/v1/auth/me").json()["active_organization_id"]
    eng = create_engine(clean_db)
    try:
        with Session(eng) as db:
            dry = rerun_string_checks(db, uuid.UUID(org_a), dry_run=True)
            db.rollback()
        assert (dry.considered, dry.rerun) == (1, 1)  # only the newest run of the revision
        assert len(a.get(f"{P}/{p['id']}/string-checks").json()) == 2  # nothing saved
        # Switch the layout to a generic module: the re-run reports the change to incomplete.
        rev = a.get(f"{P}/{p['id']}/revisions/1/design").json()
        a.c.put(
            f"{P}/{p['id']}/revisions/1/design",
            json={
                "lock_version": rev["lock_version"],
                "design": {**rev["design"], "module": MODULE},
            },
            headers=a._h(),
        )
        with Session(eng) as db:
            rep = rerun_string_checks(db, uuid.UUID(org_a))
            db.commit()
            empty = rerun_string_checks(db, uuid.UUID(org_b))
        assert rep.status_changes == [{"run_id": newest["id"], "from": "pass", "to": "incomplete"}]
        assert empty.considered == 0
        runs = a.get(f"{P}/{p['id']}/string-checks").json()
        assert runs[0]["origin"] == "batch" and runs[0]["status"] == "incomplete"
        batch = a.get(f"{P}/{p['id']}/string-checks/{runs[0]['id']}").json()
        assert batch["rerun_of"] == newest["id"] and batch["created_by_name"] is None
        audit = a.get("/api/v1/organization/audit-events").json()
        items = audit["items"] if isinstance(audit, dict) else audit
        assert any(e["action"] == "engineering.batch_rerun" for e in items)
    finally:
        eng.dispose()
    assert main(["--organization", org_b, "--dry-run"]) == 0
