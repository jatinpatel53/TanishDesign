"""Dashboard summary: counts belong to the active organization only."""

from collections.abc import Callable

import pytest

from tests.clients import Client, invite, join, signup

C = "/api/v1/catalogue"


@pytest.mark.db
def test_summary_counts_only_own_organization(new_client: Callable[[], Client]) -> None:
    a = signup(new_client, "a@example.com", "Org A")
    join(new_client, invite(a, "eng@example.com", "engineer"), "Eng")
    m = a.post(f"{C}/manufacturers", {"name": "Waaree"}).json()
    a.post(
        f"{C}/products", {"category_code": "pv_module", "manufacturer_id": m["id"], "model": "X"}
    )
    a.post("/api/v1/sourcing/suppliers", {"name": "Sun Supply"})

    r = a.get("/api/v1/organization/summary")
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["members"], s["products"], s["approved_products"], s["suppliers"]) == (2, 1, 0, 1)
    assert s["current_prices"] == 0 and s["versions_in_review"] == 0

    b = signup(new_client, "b@example.com", "Org B")
    sb = b.get("/api/v1/organization/summary").json()
    assert (sb["members"], sb["products"], sb["suppliers"]) == (1, 0, 0)
