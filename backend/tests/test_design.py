"""Roof layout API: save and reload, locking, capacity from the layout, issues block review,
roles and tenant isolation."""

from collections.abc import Callable

import pytest

from tests.clients import Client, invite, join, signup
from tests.test_catalogue import MODULE_SPEC

P = "/api/v1/projects"
C = "/api/v1/catalogue"
MODULE = {"name": "Mono 550", "length_m": 2.278, "width_m": 1.134, "power_w": 550}


def _project(cl: Client) -> dict:
    c = cl.post("/api/v1/customers", {"name": "Sharma"}).json()
    s = cl.post(f"/api/v1/customers/{c['id']}/sites", {"name": "Home"}).json()
    r = cl.post(P, {"site_id": s["id"], "assumptions": {"capacity_kwp": "3"}})
    assert r.status_code == 201, r.text
    return r.json()


def _roof(**extra: object) -> dict:
    return {
        "id": "r1",
        "name": "Main roof",
        "outline": [[0, 0], [10, 0], [10, 6], [0, 6]],
        "setback_m": 0.5,
        **extra,
    }


@pytest.mark.db
def test_save_reload_and_capacity_from_layout(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    p = _project(a)
    url = f"{P}/{p['id']}/revisions/1/design"
    empty = a.get(url).json()
    assert empty["design"]["roofs"] == [] and empty["analysis"]["module_count"] == 0
    assert empty["editable"] and empty["lock_version"] == 1
    design = {
        "module": MODULE,
        "roofs": [_roof(modules=[[0.5, 0.5], [1.654, 0.5], [2.808, 0.5], [3.962, 0.5]])],
    }
    r = a.c.put(url, json={"lock_version": 1, "design": design}, headers=a._h())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["lock_version"] == 2 and body["analysis"]["module_count"] == 4
    assert body["analysis"]["capacity_kwp"] == 2.2 and body["analysis"]["issues"] == []
    again = a.get(url).json()
    assert again["design"]["roofs"][0]["modules"][3] == [3.962, 0.5]
    proj = a.get(f"{P}/{p['id']}").json()
    assert proj["capacity_kwp"] == "2.2"
    assert proj["current_revision"]["assumptions"]["capacity_kwp"] == "2.2"
    assert proj["current_revision"]["lock_version"] == 2
    # The assumptions autosave and the design share one version number.
    r = a.c.put(url, json={"lock_version": 1, "design": design}, headers=a._h())
    assert r.status_code == 409 and r.json()["code"] == "revision_conflict"


@pytest.mark.db
def test_issues_are_saved_but_block_review(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    p = _project(a)
    url = f"{P}/{p['id']}/revisions/1/design"
    bad = {"module": MODULE, "roofs": [_roof(modules=[[0.1, 0.1], [9.5, 1]])]}
    r = a.c.put(url, json={"lock_version": 1, "design": bad}, headers=a._h())
    assert r.status_code == 200
    codes = {i["code"] for i in r.json()["analysis"]["issues"]}
    assert codes == {"in_setback", "outside_roof"}
    r = a.post(f"{P}/{p['id']}/revisions/1/submit")
    assert r.status_code == 422 and r.json()["code"] == "design_has_issues"
    assert r.json()["details"]["issue_count"] == 2
    good = {"module": MODULE, "roofs": [_roof(modules=[[1, 1]])]}
    a.c.put(url, json={"lock_version": 2, "design": good}, headers=a._h())
    assert a.post(f"{P}/{p['id']}/revisions/1/submit").status_code == 200
    r = a.c.put(url, json={"lock_version": 4, "design": good}, headers=a._h())
    assert r.status_code == 409 and r.json()["code"] == "revision_locked"
    a.post(f"{P}/{p['id']}/revisions/1/release", {})
    r2 = a.post(f"{P}/{p['id']}/revisions")
    assert r2.status_code == 201
    copied = a.get(f"{P}/{p['id']}/revisions/2/design").json()
    assert copied["design"]["roofs"][0]["modules"] == [[1.0, 1.0]]
    assert not a.get(url).json()["editable"]


@pytest.mark.db
def test_validation_roles_and_isolation(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    b = signup(new_client, "b@example.com", "Org B")
    p = _project(a)
    url = f"{P}/{p['id']}/revisions/1/design"
    put = lambda cl, d, v=1: cl.c.put(url, json={"lock_version": v, "design": d}, headers=cl._h())  # noqa: E731
    assert put(a, {"roofs": [_roof(outline=[[0, 0], [1, 1]])]}).status_code == 422
    assert put(a, {"roofs": [_roof(), _roof()]}).status_code == 422
    assert put(a, {"roofs": [_roof(setback_m=-1)]}).status_code == 422
    zero = "00000000-0000-0000-0000-000000000000"
    r = put(a, {"module": {**MODULE, "product_id": zero}})
    assert r.status_code == 422 and r.json()["code"] == "module_version_required"
    r = put(a, {"module": {**MODULE, "product_id": zero, "spec_version_id": zero}})
    assert r.status_code == 422 and r.json()["code"] == "unknown_product"
    assert b.get(url).status_code == 404
    assert put(b, {"roofs": []}).status_code == 404
    viewer = join(new_client, invite(a, "v@example.com", "viewer"), "Viewer")
    assert viewer.get(url).status_code == 200
    assert put(viewer, {"roofs": []}).status_code == 403
    sales = join(new_client, invite(a, "s@example.com", "sales"), "Sales")
    assert put(sales, {"roofs": [_roof()]}).status_code == 200


@pytest.mark.db
def test_catalogue_module_uses_approved_datasheet(new_client: Callable[[], Client]) -> None:
    owner = signup(new_client, "a@example.com", "Org A")
    approver = join(new_client, invite(owner, "ap@example.com", "catalogue_approver"), "Ap")
    b = signup(new_client, "b@example.com", "Org B")
    mid = owner.post(f"{C}/manufacturers", {"name": "Jinko Solar"}).json()["id"]
    prod = owner.post(
        f"{C}/products",
        {"category_code": "pv_module", "manufacturer_id": mid, "model": "Tiger Pro 550"},
    ).json()
    v = prod["versions"][0]
    vurl = f"{C}/products/{prod['id']}/versions/{v['id']}"
    owner.patch(vurl, {"specification": MODULE_SPEC, "source_reference": "Datasheet"})
    p = _project(owner)
    url = f"{P}/{p['id']}/revisions/1/design"
    # The client's numbers are ignored: size and power come from the datasheet.
    chosen = {**MODULE, "length_m": 1, "width_m": 1, "power_w": 1}
    chosen |= {"product_id": prod["id"], "spec_version_id": v["id"]}
    design = {"module": chosen, "roofs": [_roof(modules=[[1, 1], [2.154, 1]])]}
    put = lambda cl, v=1: cl.c.put(  # noqa: E731
        url, json={"lock_version": v, "design": design}, headers=cl._h()
    )
    r = put(owner)
    assert r.status_code == 422 and r.json()["code"] == "module_not_approved"  # still a draft
    assert owner.post(vurl + "/submit").status_code == 200
    assert approver.post(vurl + "/approve", {}).status_code == 200
    r = put(owner)
    assert r.status_code == 200, r.text
    m = r.json()["design"]["module"]
    assert (m["length_m"], m["width_m"], m["power_w"]) == (2.278, 1.134, 550.0)
    assert m["name"] == "Jinko Solar Tiger Pro 550 (v1)"
    assert r.json()["analysis"]["capacity_kwp"] == 1.1
    # Another organization cannot use our private product.
    pb = _project(b)
    r = b.c.put(
        f"{P}/{pb['id']}/revisions/1/design",
        json={"lock_version": 1, "design": design},
        headers=b._h(),
    )
    assert r.status_code == 422 and r.json()["code"] == "unknown_product"
    # A product that is not a module is refused.
    inv = owner.post(
        f"{C}/products",
        {"category_code": "string_inverter", "manufacturer_id": mid, "model": "Inv 10"},
    ).json()
    bad = {**chosen, "product_id": inv["id"], "spec_version_id": inv["versions"][0]["id"]}
    r = owner.c.put(url, json={"lock_version": 2, "design": {"module": bad}}, headers=owner._h())
    assert r.status_code == 422 and r.json()["code"] == "not_a_module"
