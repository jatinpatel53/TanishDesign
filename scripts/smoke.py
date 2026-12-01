"""End-to-end smoke test against a running stack. Standard library only.

    python scripts/smoke.py                       # host: web on :3000, api on :8000
    docker compose run --rm --no-deps -v ./scripts:/scripts api \
        python /scripts/smoke.py --web http://web:3000 --api http://api:8000 \
        --storage http://gcs:4443

Creates throwaway users with random emails. Exit code 0 means every check passed.
Never point this at production."""

import argparse
import http.cookiejar
import json
import secrets
import sys
import urllib.error
import urllib.request
from typing import Any

PASSWORD = "smoke-test-password-" + secrets.token_hex(4)
failures: list[str] = []


class Browser:
    """One cookie jar, like one browser. Sends the CSRF header on writes."""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def csrf(self) -> str:
        return next((c.value for c in self.jar if c.name == "tsdc_csrf"), "")

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method)  # noqa: S310
        req.add_header("Content-Type", "application/json")
        if method != "GET":
            req.add_header("X-CSRF-Token", self.csrf())
        try:
            with self.opener.open(req, timeout=15) as res:
                raw = res.read()
                status = res.status
        except urllib.error.HTTPError as err:
            raw, status = err.read(), err.code
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, raw.decode(errors="replace")


def swap(url: str, base: str | None) -> str:
    """Point a browser-facing storage URL at another origin (scheme://host:port)."""
    if not base:
        return url
    parts = url.split("/", 3)
    return base.rstrip("/") + "/" + (parts[3] if len(parts) > 3 else "")


def direct(method: str, url: str, data: bytes, headers: dict[str, str]) -> int:
    req = urllib.request.Request(url, data=data, method=method, headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=15) as res:  # noqa: S310
            return int(res.status)
    except urllib.error.HTTPError as err:
        return err.code


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=15) as res:  # noqa: S310
        return bytes(res.read())


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok:
        failures.append(name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--web", default="http://localhost:3000")
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument(
        "--storage",
        default=None,
        help="reach the storage emulator here instead of the browser URL (inside compose)",
    )
    args = ap.parse_args()
    run = secrets.token_hex(3)
    owner_email, eng_email, other_email = (
        f"{p}-{run}@example.com" for p in ("owner", "eng", "other")
    )

    st, body = Browser(args.api).call("GET", "/readyz")
    check("api ready", st == 200 and body.get("status") == "ready", body)

    owner = Browser(args.web)
    st, me = owner.call(
        "POST",
        "/api/v1/auth/register",
        {
            "email": owner_email,
            "full_name": "Smoke Owner",
            "password": PASSWORD,
            "organization_name": f"Smoke Org {run}",
        },
    )
    check("register owner", st == 201 and bool(owner.csrf()), me)

    st, inv = owner.call(
        "POST",
        "/api/v1/organization/invitations",
        {"email": eng_email, "role": "engineer"},
    )
    check(
        "create invitation",
        st == 201 and "/invite#" in str((inv or {}).get("accept_url")),
        inv,
    )
    token = str(inv["accept_url"]).split("#", 1)[1] if st == 201 else ""

    eng = Browser(args.web)
    st, body = eng.call(
        "POST",
        "/api/v1/invitations/accept",
        {"token": token, "full_name": "Smoke Engineer", "password": PASSWORD},
    )
    check("accept invitation", st == 200, body)
    st, body = eng.call("POST", "/api/v1/invitations/accept", {"token": token})
    check("invitation is single use", st in (403, 410), (st, body))

    st, members = owner.call("GET", "/api/v1/organization/members")
    emails = {m["email"] for m in members} if st == 200 else set()
    check("members list", emails == {owner_email, eng_email}, members)
    eng_mid = next(
        (m["membership_id"] for m in members if m["email"] == eng_email), None
    )

    st, audit = owner.call("GET", "/api/v1/organization/audit-events")
    actions = {e["action"] for e in audit["items"]} if st == 200 else set()
    check(
        "audit log has events",
        {"organization.created", "invitation.created", "member.joined"} <= actions,
        actions,
    )
    check(
        "audit events carry request ids",
        st == 200 and all(e["request_id"] for e in audit["items"]),
        audit,
    )
    st, _ = eng.call("GET", "/api/v1/organization/audit-events")
    check("engineer cannot read audit log", st == 403, st)

    other = Browser(args.web)
    st, _ = other.call(
        "POST",
        "/api/v1/auth/register",
        {
            "email": other_email,
            "full_name": "Other Owner",
            "password": PASSWORD,
            "organization_name": f"Other Org {run}",
        },
    )
    check("register second tenant", st == 201, st)
    st, _ = other.call(
        "PATCH", f"/api/v1/organization/members/{eng_mid}", {"role": "viewer"}
    )
    check("other tenant cannot change our member", st == 404, st)
    st, _ = other.call("DELETE", f"/api/v1/organization/members/{eng_mid}")
    check("other tenant cannot remove our member", st == 404, st)
    st, members_after = owner.call("GET", "/api/v1/organization/members")
    check(
        "our members unchanged",
        {(m["email"], m["role"]) for m in members_after}
        == {(owner_email, "owner"), (eng_email, "engineer")},
        members_after,
    )

    pdf = b"%PDF-1.4\n% smoke test\n" + secrets.token_bytes(64)
    st, created = owner.call(
        "POST",
        "/api/v1/organization/files",
        {
            "purpose": "datasheet",
            "filename": "smoke.pdf",
            "content_type": "application/pdf",
            "size_bytes": len(pdf),
        },
    )
    check("request upload", st == 201, created)
    if st == 201:
        up = created["upload"]
        st_up = direct(up["method"], swap(up["url"], args.storage), pdf, up["headers"])
        check("upload straight to storage", st_up in (200, 201), st_up)
        fid = created["file"]["id"]
        st, done = owner.call("POST", f"/api/v1/organization/files/{fid}/complete")
        check("upload verified", st == 200 and done.get("status") == "ready", done)
        st, info = owner.call("GET", f"/api/v1/organization/files/{fid}")
        got = fetch(swap(info["download_url"], args.storage)) if st == 200 else b""
        check("download matches upload", got == pdf, len(got))
        st, _ = other.call("GET", f"/api/v1/organization/files/{fid}")
        check("other tenant cannot see our file", st == 404, st)
    st, bad = owner.call(
        "POST",
        "/api/v1/organization/files",
        {
            "purpose": "datasheet",
            "filename": "x.html",
            "content_type": "text/html",
            "size_bytes": 10,
        },
    )
    check("disallowed file type refused", st == 422, bad)

    # Catalogue: the owner drafts a module, a separate approver approves it.
    st, inv2 = owner.call(
        "POST",
        "/api/v1/organization/invitations",
        {"email": f"approver-{run}@example.com", "role": "catalogue_approver"},
    )
    approver = Browser(args.web)
    if st == 201:
        approver.call(
            "POST",
            "/api/v1/invitations/accept",
            {
                "token": str(inv2["accept_url"]).split("#", 1)[1],
                "full_name": "Smoke Approver",
                "password": PASSWORD,
            },
        )
    st, maker = owner.call(
        "POST", "/api/v1/catalogue/manufacturers", {"name": f"Smoke Maker {run}"}
    )
    check("create manufacturer", st == 201, maker)
    st, prod = owner.call(
        "POST",
        "/api/v1/catalogue/products",
        {
            "category_code": "pv_module",
            "manufacturer_id": (maker or {}).get("id"),
            "model": "Smoke 550",
            "mpn": f"SMK-{run}",
        },
    )
    check("create product", st == 201, prod)
    if st == 201:
        vurl = f"/api/v1/catalogue/products/{prod['id']}/versions/{prod['versions'][0]['id']}"
        spec = {
            "pmax_w": 550,
            "voc_v": 49.6,
            "isc_a": 13.9,
            "vmp_v": 41.8,
            "imp_a": 13.16,
            "max_system_voltage_v": 1500,
            "length_mm": 2278,
            "width_mm": 1134,
        }
        st, _ = owner.call(
            "PATCH",
            vurl,
            {"specification": spec, "source_reference": "Smoke datasheet"},
        )
        check("fill specification", st == 200, st)
        st, _ = owner.call("POST", vurl + "/submit")
        check("submit for review", st == 200, st)
        st, body = owner.call("POST", vurl + "/approve", {})
        check("author cannot approve own version", st == 403, (st, body))
        st, done = approver.call("POST", vurl + "/approve", {"note": "smoke"})
        check(
            "approver approves", st == 200 and done["current_version"] is not None, done
        )
        st, body = owner.call("PATCH", vurl, {"specification": {}})
        check("approved version is frozen", st == 409, (st, body))
        st, _ = other.call("GET", f"/api/v1/catalogue/products/{prod['id']}")
        check("other tenant cannot see our product", st == 404, st)

    # Sourcing: a private supplier price for the product, then a price change with history.
    if isinstance(prod, dict) and "id" in prod:
        st, sup = owner.call(
            "POST",
            "/api/v1/sourcing/suppliers",
            {"name": f"Smoke Supplier {run}", "country_code": "IN"},
        )
        check("create supplier", st == 201, sup)
        st, off = owner.call(
            "POST",
            "/api/v1/sourcing/offers",
            {
                "supplier_id": (sup or {}).get("id"),
                "product_id": prod["id"],
                "region_code": "IN-GJ",
                "currency_code": "INR",
                "unit_price": "11250.50",
                "source": "Smoke quote",
            },
        )
        check(
            "add supplier price", st == 201 and off.get("unit_price") == "11250.5", off
        )
        if st == 201:
            st, new = owner.call(
                "POST",
                f"/api/v1/sourcing/offers/{off['id']}/replace",
                {"unit_price": "10990", "source": "Smoke revised quote"},
            )
            st2, hist = eng.call(
                "GET", f"/api/v1/sourcing/offers/{(new or {}).get('id')}/history"
            )
            check(
                "price change keeps history",
                st == 201
                and st2 == 200
                and [h["unit_price"] for h in hist] == ["10990", "11250.5"],
                (st, st2, hist),
            )
            st, _ = eng.call(
                "PATCH", f"/api/v1/sourcing/offers/{new['id']}", {"notes": "x"}
            )
            check("engineer cannot change prices", st == 403, st)
            st, _ = other.call("GET", f"/api/v1/sourcing/offers/{new['id']}")
            check("other tenant cannot see our prices", st == 404, st)
            st, html = owner.call("GET", f"/app/catalogue/{prod['id']}")
            check(
                "product page shows supplier price",
                st == 200 and "10,990" in str(html),
                st,
            )
        st, html = owner.call("GET", "/app/suppliers")
        check("suppliers page", st == 200 and f"Smoke Supplier {run}" in str(html), st)

    # Import: a spreadsheet is checked row by row, then published as drafts in one go.
    csv_text = (
        "category,manufacturer,model,mpn,pmax_w\n"
        f"pv_module,Smoke Maker {run},Smoke 550 again,SMK-{run},550\n"
        f"pv_module,Smoke Maker {run},=1+2 Smoke {run},SMKI-{run},540\n"
        "pv_module,,No maker,X1,abc\n"
    ).encode()
    st, created = owner.call(
        "POST",
        "/api/v1/organization/files",
        {
            "purpose": "catalogue_import",
            "filename": "smoke-import.csv",
            "content_type": "text/csv",
            "size_bytes": len(csv_text),
        },
    )
    job: Any = None
    if st == 201:
        up = created["upload"]
        direct(up["method"], swap(up["url"], args.storage), csv_text, up["headers"])
        fid = created["file"]["id"]
        owner.call("POST", f"/api/v1/organization/files/{fid}/complete")
        st, _ = eng.call("POST", "/api/v1/catalogue/imports", {"file_id": fid})
        check("engineer cannot import", st == 403, st)
        st, job = owner.call("POST", "/api/v1/catalogue/imports", {"file_id": fid})
    check(
        "import preview checks rows",
        st == 201
        and (job["valid_rows"], job["duplicate_rows"], job["error_rows"]) == (1, 1, 1),
        job,
    )
    if st == 201:
        st, done = owner.call("POST", f"/api/v1/catalogue/imports/{job['id']}/publish")
        check(
            "import publishes drafts",
            st == 200 and done["status"] == "published" and done["created_rows"] == 1,
            done,
        )
        st, html = owner.call("GET", f"/app/catalogue/import/{job['id']}")
        check("import page", st == 200 and "smoke-import.csv" in str(html), st)
    st, text = eng.call("GET", "/api/v1/catalogue/export.csv?category=pv_module")
    check(
        "catalogue export escapes formulas",
        st == 200 and f"'=1+2 Smoke {run}" in str(text) and "Smoke 550" in str(text),
        (st, str(text)[:200]),
    )
    st, text = owner.call("GET", "/api/v1/sourcing/offers/export.csv")
    check("price export", st == 200 and f"Smoke Supplier {run}" in str(text), st)
    st, text = other.call("GET", "/api/v1/sourcing/offers/export.csv")
    check(
        "other tenant's price export is empty",
        st == 200 and f"Smoke Supplier {run}" not in str(text),
        st,
    )

    # Customers and contacts (Phase 3.1).
    st, cust = owner.call(
        "POST",
        "/api/v1/customers",
        {
            "name": f"Smoke Customer {run}",
            "customer_type": "commercial",
            "city": "Pune",
            "primary_contact": {"name": "Smoke Contact", "phone": "+91 98765 43210"},
        },
    )
    check(
        "create customer with contact",
        st == 201 and isinstance(cust, dict) and len(cust.get("contacts", [])) == 1,
        cust,
    )
    if isinstance(cust, dict) and "id" in cust:
        st, _ = other.call("GET", f"/api/v1/customers/{cust['id']}")
        check("other tenant cannot see our customer", st == 404, st)
        st, html = owner.call("GET", f"/app/customers/{cust['id']}")
        check("customer page shows contact", st == 200 and "Smoke Contact" in str(html), st)
        st, site = owner.call(
            "POST",
            f"/api/v1/customers/{cust['id']}/sites",
            {"name": "Smoke Rooftop", "latitude": "18.5204", "longitude": "73.8567",
             "roof_area_m2": "85", "sanctioned_load_kw": "7.5"},
        )
        check(
            "create site with exact decimals",
            st == 201 and isinstance(site, dict) and site.get("sanctioned_load_kw") == "7.5",
            site,
        )
        if isinstance(site, dict) and "id" in site:
            st, _ = other.call("GET", f"/api/v1/sites/{site['id']}")
            check("other tenant cannot see our site", st == 404, st)
            st, html = owner.call("GET", f"/app/sites/{site['id']}")
            check("site page shows rough size", st == 200 and "8.5 kWp" in str(html), st)
            # Projects (Phase 3.3).
            st, proj = owner.call(
                "POST",
                "/api/v1/projects",
                {"site_id": site["id"], "assumptions": {"capacity_kwp": "5",
                                                         "tariff_per_kwh": "8"}},
            )
            check(
                "create project with estimate",
                st == 201
                and isinstance(proj, dict)
                and proj["current_revision"]["estimate"]["annual_generation_kwh"] == "7095",
                proj,
            )
            if isinstance(proj, dict) and "id" in proj:
                st, _ = other.call("GET", f"/api/v1/projects/{proj['id']}")
                check("other tenant cannot see our project", st == 404, st)
                # Roof layout (Phase 4.1): saved with the revision, checked by the server.
                st, des = owner.call(
                    "PUT",
                    f"/api/v1/projects/{proj['id']}/revisions/1/design",
                    {
                        "lock_version": proj["current_revision"]["lock_version"],
                        "design": {
                            "module": {"length_m": 2.278, "width_m": 1.134, "power_w": 550},
                            "roofs": [
                                {
                                    "id": "r1",
                                    "name": "Main roof",
                                    "outline": [[0, 0], [10, 0], [10, 6], [0, 6]],
                                    "setback_m": 0.5,
                                    "modules": [[1, 1], [2.2, 1]],
                                }
                            ],
                        },
                    },
                )
                check(
                    "save roof layout",
                    st == 200
                    and isinstance(des, dict)
                    and des["analysis"]["capacity_kwp"] == 1.1
                    and des["analysis"]["issues"] == [],
                    des,
                )
                st, _ = other.call("GET", f"/api/v1/projects/{proj['id']}/revisions/1/design")
                check("other tenant cannot see our layout", st == 404, st)
                st, rev = owner.call(
                    "POST", f"/api/v1/projects/{proj['id']}/revisions/1/submit"
                )
                st2, rev = owner.call(
                    "POST", f"/api/v1/projects/{proj['id']}/revisions/1/release", {}
                )
                check(
                    "submit and release revision",
                    st == 200 and st2 == 200 and rev.get("status") == "released",
                    rev,
                )
                st, html = owner.call("GET", f"/app/projects/{proj['id']}")
                check(
                    "project page shows estimate",
                    st == 200 and "1,561 kWh" in str(html) and "PRJ-" in str(html),
                    st,
                )
                st, html = owner.call("GET", f"/app/projects/{proj['id']}/design")
                check(
                    "design studio page renders",
                    st == 200 and "Roof layout" in str(html) and "Layout checks" in str(html),
                    st,
                )
                st, runs = owner.call("GET", f"/api/v1/projects/{proj['id']}/string-checks")
                check("string check history lists", st == 200 and runs == [], st)
                st, html = owner.call("GET", f"/app/projects/{proj['id']}/checks")
                check(
                    "string check page renders",
                    st == 200 and "String check" in str(html) and "not a certificate" in str(html),
                    st,
                )
                st, boms = owner.call("GET", f"/api/v1/projects/{proj['id']}/boms")
                check("BOM list starts empty", st == 200 and boms == [], st)
                st, html = owner.call("GET", f"/app/projects/{proj['id']}/bom")
                check(
                    "BOM page renders",
                    st == 200 and "Build the bill of materials" in str(html),
                    st,
                )
                st, docs = other.call("GET", f"/api/v1/projects/{proj['id']}/documents")
                check("other tenant cannot list documents", st == 404, st)
    st, html = owner.call("GET", f"/app/customers?q=Smoke+Customer+{run}")
    check("customer list shows customer", st == 200 and f"Smoke Customer {run}" in str(html), st)
    st, text = other.call("GET", "/api/v1/customers/export.csv")
    check(
        "other tenant's customer export is empty",
        st == 200 and f"Smoke Customer {run}" not in str(text),
        st,
    )

    # Plans and billing (Phase 7). The smoke run does not create plans, so only shapes are checked.
    st, bill = owner.call("GET", "/api/v1/organization/billing")
    check(
        "billing summary",
        st == 200 and isinstance(bill, dict) and set(bill.get("limits", {})) == {
            "members", "active_projects", "documents_per_month"
        },
        st,
    )
    st, html = owner.call("GET", "/app/billing")
    check("billing page renders", st == 200 and "Plan &amp; billing" in str(html), st)
    st, _ = owner.call("GET", "/api/v1/platform/me")
    check("platform admin API hidden from tenants", st == 404, st)
    st, _ = owner.call("GET", "/app/platform")
    check("platform admin page hidden from tenants", st == 404, st)
    st, _ = owner.call("GET", "/api/v1/platform/jnm-stock")
    check("JNM stock access controls hidden from tenants", st == 404, st)
    st, body = owner.call("GET", "/api/v1/jnm-stock")
    check(
        "JNM stock closed to companies without access",
        st == 403 and isinstance(body, dict) and body.get("code") == "jnm_stock_not_granted",
        st,
    )
    st, html = owner.call("GET", "/app/jnm-stock")
    check("JNM stock page explains access", st == 200 and "not available to your company" in str(html), st)
    st, body = other.call("POST", "/api/v1/billing/webhooks/razorpay", {"event": "x"})
    check("webhook for a provider not in use is unknown", st == 404, st)
    st, body = other.call("POST", "/api/v1/billing/webhooks/test", {"id": "evt_smoke"})
    check(
        "unsigned payment webhook rejected",
        st == 400 and isinstance(body, dict) and body.get("code") == "signature_missing",
        body,
    )

    # Inventory (Phase 7.4): a receipt, a refused oversell, and the screens.
    st, whs = owner.call(
        "POST", "/api/v1/inventory/warehouses", {"code": f"S{run[-6:].upper()}", "name": "Smoke store"}
    )
    st2, itm = owner.call(
        "POST", "/api/v1/inventory/items", {"sku": f"SMOKE-{run}", "name": "Smoke cable", "unit_code": "m"}
    )
    check("create warehouse and stock item", st == 201 and st2 == 201, (whs, itm))
    if st == 201 and st2 == 201:
        mv = {"warehouse_id": whs["id"], "item_id": itm["id"], "kind": "receipt", "quantity": "10"}
        st, posted = owner.call("POST", "/api/v1/inventory/movements", mv)
        check(
            "stock receipt updates balance",
            st == 201 and posted["movements"][0]["balance_after"] == "10.000",
            posted,
        )
        st, body = owner.call(
            "POST", "/api/v1/inventory/movements", {**mv, "kind": "issue", "quantity": "11"}
        )
        check("stock never goes negative", st == 409 and body.get("code") == "insufficient_stock", body)
        st, _ = other.call("GET", f"/api/v1/inventory/items/{itm['id']}")
        check("other tenant cannot see our stock", st == 404, st)
        st, html = owner.call("GET", f"/app/inventory/{itm['id']}")
        check("stock item page renders", st == 200 and "Stock ledger" in str(html), st)

        # Purchasing (Phase 7.5): request -> approval -> quote -> order -> receipt into stock.
        sup_id = sup.get("id") if isinstance(locals().get("sup"), dict) else None
        st, pr = owner.call(
            "POST",
            "/api/v1/procurement/requests",
            {"title": "Smoke cable top-up", "lines": [{"item_id": itm["id"], "quantity": "25"}]},
        )
        check("create purchase request", st == 201 and pr.get("status") == "draft", pr)
        if st == 201 and sup_id:
            owner.call("POST", f"/api/v1/procurement/requests/{pr['id']}/submit")
            st, pr = owner.call("POST", f"/api/v1/procurement/requests/{pr['id']}/approve", {})
            check("approve purchase request", st == 200 and pr.get("status") == "approved", pr)
            st, pr = owner.call(
                "POST", f"/api/v1/procurement/requests/{pr['id']}/quotes", {"supplier_id": sup_id}
            )
            quote = pr["quotes"][0]["id"] if st == 201 else ""
            st, pr = owner.call(
                "POST",
                f"/api/v1/procurement/quotes/{quote}/record",
                {"lines": [{"request_line_id": pr["lines"][0]["id"], "unit_price": "41.5"}]},
            )
            check("record supplier quote", st == 200 and pr["quotes"][0]["total"] == "1037.50", pr)
            st, po = owner.call(
                "POST", f"/api/v1/procurement/quotes/{quote}/order", {"warehouse_id": whs["id"]}
            )
            check("order from quote", st == 201 and po.get("status") == "draft", po)
            if st == 201:
                owner.call("POST", f"/api/v1/procurement/orders/{po['id']}/issue")
                st, po = owner.call(
                    "POST",
                    f"/api/v1/procurement/orders/{po['id']}/receive",
                    {"lines": [{"line_id": po["lines"][0]["id"], "quantity": "25"}]},
                )
                st2, item_now = owner.call("GET", f"/api/v1/inventory/items/{itm['id']}")
                check(
                    "receiving an order adds stock",
                    st == 201 and po.get("status") == "received" and item_now["on_hand"] == "35.000",
                    (po, item_now),
                )
                st, html = owner.call("GET", f"/app/purchasing/orders/{po['id']}")
                check("purchase order page renders", st == 200 and "Deliveries" in str(html), st)
                st, html = owner.call("GET", f"/app/purchasing/requests/{pr['id']}")
                check("purchase request page renders", st == 200 and "Supplier quotes" in str(html), st)
                st, _ = other.call("GET", f"/api/v1/procurement/orders/{po['id']}")
                check("other tenant cannot see our orders", st == 404, st)

    for path in (
        "/app",
        "/app/members",
        "/app/billing",
        "/app/inventory",
        "/app/purchasing",
        "/app/purchasing?tab=orders",
        "/app/audit",
        "/app/branding",
        "/app/catalogue/import",
        "/app/customers/new",
        "/app/projects",
        "/app/projects/new",
        "/invite",
        "/login",
    ):
        st, _ = owner.call("GET", path)
        check(f"page {path}", st == 200, st)

    # Catalogue screens render real data for the signed-in tenant.
    st, html = owner.call("GET", "/app/catalogue?q=Smoke")
    check("catalogue list shows product", st == 200 and "Smoke 550" in str(html), st)
    st, html = owner.call("GET", "/app/catalogue/new")
    check("add product page", st == 200 and "Create product" in str(html), st)
    if isinstance(prod, dict) and "id" in prod:
        st, html = owner.call("GET", f"/app/catalogue/{prod['id']}")
        check(
            "product page shows approved version",
            st == 200
            and "Approved specification" in str(html)
            and "550 W" in str(html),
            st,
        )
        st, html = other.call("GET", f"/app/catalogue/{prod['id']}")
        check("other tenant gets not found page", st == 404, st)
    st, html = approver.call("GET", "/app/catalogue/review")
    check(
        "review queue page",
        st == 200 and "Nothing is waiting for review" in str(html),
        st,
    )

    st, _ = owner.call("POST", "/api/v1/auth/logout")
    check("logout", st == 204, st)
    st, _ = owner.call("GET", "/api/v1/auth/me")
    check("signed out session is rejected", st == 401, st)

    print(f"\n{'ALL PASSED' if not failures else f'{len(failures)} FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
