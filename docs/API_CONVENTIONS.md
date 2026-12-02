# API and Integration Conventions

- Prefix: `/api/v1`.
- JSON request/response; Pydantic validation at boundaries.
- UUID identifiers and UTC ISO-8601 timestamps.
- Error structure: `code`, `message`, optional `details`, `request_id`.
- List endpoints support `limit`, `cursor` (or documented page pagination), filters and stable sort.
- Never accept `organization_id` as authority from request body; resolve from authenticated membership and explicit active organization context.
- Use idempotency keys for imports, payment events, stock posting and purchase-order creation.
- File uploads use a two-step authorized upload flow: the API issues a short-lived V4 signed URL for a private Cloud Storage object, the browser uploads directly, then the API confirms, checks size/MIME/checksum and records metadata.
- Health: `GET /healthz` (liveness, no dependencies) and `GET /readyz` (checks database). Internal task endpoints live under `/internal/` and are not exposed through the public API docs.
- API changes are documented in OpenAPI and tested for backward compatibility.
- External integrations use adapters and webhook signature validation.

## Authentication (Phase 1.2)
- `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`.
- Server-side sessions: the `tsdc_session` cookie (HttpOnly, SameSite=Lax, Secure in hosted envs) holds a random
  token; the database stores only its SHA-256. Absolute lifetime 7 days, idle timeout 24 hours.
- CSRF: every authenticated non-GET request must send `X-CSRF-Token` equal to the `tsdc_csrf` cookie
  (an HMAC of the session token). Missing or wrong token returns 403 `csrf_failed`.
- Passwords: Argon2id, 12–128 characters. Login failures are recorded in `login_attempts`; 5 failures per email or
  50 per IP within 15 minutes return 429 `too_many_attempts`. Wrong password and unknown email return the same 401.
- The browser calls the API at the same origin under `/api/*`. On Cloud Run that goes through the web app's
  proxy, because `*.run.app` hosts are different sites and would block the session cookie. Self-hosted, the
  Cloudflare Tunnel routes `/api/` straight to the API (operations/PERFORMANCE.md) and the proxy is only a
  fallback; there `TRUST_CF_CONNECTING_IP=true` makes the sign-in limits use Cloudflare's `CF-Connecting-IP`.
  Never set it where the API can be reached without Cloudflare: the header could then be forged.
- `GET /auth/me` (also returned by login, register, organization switch and invitation accept) carries the
  shell flags `platform_admin` (this user is the platform owner) and `tsd_stock` (the active company may see
  TSD stock), so the web app needs one call per page. The platform endpoints still check on every request.
- The daily cleanup job deletes sessions that ended more than 30 days ago and `login_attempts` older than 30 days.

## Organizations, roles and invitations (Phase 1.3)
- Tenant context = the session's active organization **plus** a live active-membership check on every request
  (`app/tenancy/context.py`). A removed member loses access on their next request.
- `POST /api/v1/auth/active-organization {organization_id}` switches organization; an organization the user
  is not a member of returns 404 (never 403), so other tenants' IDs cannot be probed.
- `/api/v1/organization/...` always means the active organization. There is no organization ID in these paths.
  - `GET members` (any member); `PATCH members/{id} {role}` and `DELETE members/{id}` (owner/admin).
  - `GET/POST invitations`, `DELETE invitations/{id}` (owner/admin).
- Role rules: owner and admin manage members; only an owner can grant, change or remove the owner role; nobody
  changes their own membership; an organization always keeps at least one owner.
- Invitations: random token, only its SHA-256 stored, valid 7 days, single use; a new invitation for the same email
  replaces the pending one. The accept link is `/invite#<token>`: the token sits in the URL fragment and in POST
  bodies (`/api/v1/invitations/preview`, `/accept`), so it never appears in server or Cloud Run request logs.
- No email provider yet (Open Decision #4): the inviter copies the link. Accepting creates the account if the email
  has none; an existing account must sign in first, and the signed-in email must match the invitation.

## Audit log (Phase 1.4)
- Every change that matters is written to `audit_events` through `app.audit.record()`, **in the same transaction**
  as the change, so a rolled-back or rejected request leaves no event. Each row carries the organization, the actor,
  the resource, the request ID (`X-Request-ID`, the same value as in Cloud Logging) and small JSON metadata.
- Rows are append-only: a database trigger rejects UPDATE and DELETE. Unknown action names and metadata keys that
  look like secrets (`password`, `token`, `secret`, `hash`, `cookie`) are refused in code.
- Recorded actions: `user.registered`, `organization.created`, `auth.login`, `auth.logout`,
  `auth.organization_switched`, `member.role_changed`, `member.removed`, `member.joined`, `invitation.created`,
  `invitation.revoked`, `invitation.accepted`, plus the file, catalogue and sourcing actions listed in their sections.
  The full list is `ACTIONS` in `backend/app/audit/service.py`. Failed sign-ins stay in `login_attempts`, not in the audit log.
- `GET /api/v1/organization/audit-events?limit=50&cursor=…&action=…` (owner/admin) returns
  `{items, next_cursor}`, newest first, active organization only. The cursor is opaque; pass `next_cursor` back.
- Web: **Activity log** page at `/app/audit`, shown in the header for owners and admins.

## Hardening (Phase 1.5)
- Request bodies reject unknown fields with 422 (`app/api/schemas.py: StrictIn`). Tenant and actor IDs are always
  derived on the server; a body that carries `organization_id`, `user_id` or similar is refused, not ignored.
- If the session's active organization stops being valid (membership removed, organization suspended),
  `GET /api/v1/auth/me` moves the session to the user's first remaining organization, or to none. Tenant routes
  in the meantime return 403 `not_a_member`.

## Files (Phase 2.1)
- Files never pass through the API. Flow: `POST /api/v1/organization/files {purpose, filename, content_type,
  size_bytes}` returns the file record (status `pending`) and an `upload` (method, URL, exact headers). The browser
  sends the bytes there, then calls `POST /files/{id}/complete`. Only then is the file `ready` and usable.
- Hosted: V4 signed `PUT` URLs (15 minutes) that bind `Content-Type` and the exact size through
  `x-goog-content-length-range`, signed key-less through IAM signBlob. Locally: plain `fake-gcs-server` URLs.
- `complete` re-checks the stored object: size, content type, and the file signature of the first 4 KB
  (PDF, PNG, JPEG, WebP, XLSX zip, UTF-8 CSV). A mismatch deletes the object, marks the file `rejected` and
  returns 422. Completing twice is harmless. Only the uploader can complete; any member can read a ready file.
- Purposes and limits: `datasheet` (PDF, 25 MB), `product_image` (PNG/JPEG/WebP, 10 MB; no SVG),
  `catalogue_import` (CSV/XLSX, 20 MB; owner, admin, catalogue editor). Viewers cannot upload.
- Object keys are `org/<org id>/<purpose>/<file id>`: no user text, so a filename cannot choose a location.
  The original name is cleaned (no paths or control characters) and only used for `Content-Disposition:
  attachment` on download (5-minute signed URL). Files are never served inline.
- Audit: `file.uploaded`, `file.rejected`. Virus scanning is not in place yet; it is tracked for Phase 8.

## Catalogue (Phase 2.2)
- Base path `/api/v1/catalogue`. Tenants see their own records plus **approved** global records
  (`owner_organization_id` NULL); global records are read-only (403 `global_read_only`), global drafts are invisible.
- Manufacturers are private per organization (no cross-tenant name clashes or leaks); a name that matches a global
  manufacturer returns 409 with the existing ID. Names and part numbers are normalised for duplicate detection
  (`JKM-550M 72HL4/V` = `jkm550m72hl4v`); a duplicate returns 409 with `details.existing_product_id`.
- Technical data lives only in specification versions: `draft → in_review → approved`, a returned review goes back to
  `draft` with a note. Approving retires the previous approved version (its `effective_to` is set). One open version
  per product; approved and retired versions are frozen by a database trigger.
- Typed fields per category (`GET /categories` returns them with units, limits and required flags). Unknown values are
  left out, never stored as 0; unknown keys, wrong types and out-of-range values return 422 with a list.
  Required fields and a source reference are needed before a version can be sent for review.
- Roles: owner, admin and catalogue editor create and edit; owner, admin and catalogue approver approve. Nobody
  approves a version they created, edited or submitted (API 403 `separation_of_duties`, plus a database check).
  A one-person company therefore needs a second member with an approver role before anything can be approved.
- Manufacturer and part number lock after the first approval; SKU, GTIN and HSN can still change.
- A version's datasheet must be a `ready` PDF from the same organization's stored files.
- Audit: `catalogue.manufacturer_created`, `product.created`, `product.updated`, `spec_version.created|updated|
  submitted|returned|approved|retired`.

## Sourcing: suppliers and prices (Phase 2.4)
- Base path `/api/v1/sourcing`. Every member can read; owner, admin and procurement create and change.
- Suppliers (`/suppliers`) are private to the organization; platform suppliers (`organization_id` NULL) are
  read-only (403 `global_read_only`). Names are normalised; a duplicate returns 409 with `details.existing_supplier_id`.
  Optional GSTIN (15 characters), email, phone, website, notes. Inactive suppliers take no new offers.
- Offers (`/offers`) are **always private to one organization**, even for global products and platform suppliers.
  An offer is a price for one supplier, product, region (`IN` or `IN-GJ`) and currency over `[valid_from, valid_to)`.
  Prices and quantities are exact decimal **strings** in JSON (`"11250.5"`); never parse them into floats for maths.
- Price fields never change (database trigger; offers cannot be deleted either). A new price is
  `POST /offers/{id}/replace {unit_price, source, valid_from?}`: the old offer ends where the new one starts, and
  `GET /offers/{id}/history` returns the whole chain, newest first. `PATCH /offers/{id}` changes only the other terms
  (MOQ, lead time, availability, end date, supplier SKU, notes).
- Two offers for the same supplier, product, region and currency cannot overlap in time (exclusion constraint;
  409 `offer_overlap` with `details.existing_offer_id`).
- `GET /offers?product_id&supplier_id&region_code&state=current|scheduled|expired|all&cursor` (default `current`).
- Offers never change products or specifications. TSD inventory will be a separate module, never an offer.
- Audit: `supplier.created`, `supplier.updated`, `offer.created`, `offer.updated`, `offer.replaced` (old and new price).
- Web: **Suppliers** page (`/app/suppliers`, supplier detail with current prices) and a **Supplier prices** section on
  each product page (add price, new price, end now, price history).

## Catalogue import and export (Phase 2.5)
- Flow: upload the file with purpose `catalogue_import` (CSV UTF-8 or XLSX, 20 MB) → `POST /api/v1/catalogue/imports
  {file_id}` reads it into staging rows and returns the preview → `POST /imports/{id}/publish` or `/cancel`.
  Owner, admin and catalogue editor only. One import per file: posting the same `file_id` again returns the existing
  import (200), and publishing twice is harmless, so retries are safe without an idempotency key.
- File rules: first row = column names (case and spaces ignored: `Pmax W` = `pmax_w`), comma or semicolon separated,
  at most 5,000 rows, 200 columns and 1,000 characters per cell. Unknown columns fail the whole file (status
  `failed`, `error` says which), so a typo never silently drops data. XLSX: first sheet only, cell values not
  formulas, zip-bomb and XML-bomb protected (defusedxml). The SHA-256 of the file and the importer version are stored.
- Columns: `category` and `model` (required), `manufacturer`, `mpn`, `sku`, `gtin`, `hsn_code`, `country_of_origin`,
  `source_reference`, then the specification keys of the row's category. `GET /imports/template.csv?category=` gives
  the exact header. Blank = unknown (never 0). Numbers use `.` and no thousands separators; yes/no fields take
  yes/no/true/false/1/0; choice fields are matched case-insensitively.
- Each row is `valid`, `error` (every problem listed), or `duplicate`: same manufacturer + normalised MPN or same SKU
  as an existing product of this organization (`duplicate_of_product_id`) or as an earlier row in the file
  (`duplicate_of_row`). Manufacturers are matched by normalised name (own first, then global); unknown ones are
  created on publish.
- Publish creates all `valid` rows as **draft** products with a draft version 1, in one transaction, and checks
  duplicates again against the catalogue as it is then. Approved data is never touched; imported products still go
  through review. Rows that fail or already exist are skipped and stay visible. A conflicting concurrent change
  rolls everything back (409 `publish_conflict`).
- `GET /imports`, `GET /imports/{id}`, `GET /imports/{id}/rows?status=valid|error|duplicate|created&after=&limit=`.
- Export: `GET /api/v1/catalogue/export.csv?category=&scope=` (approved data; with a category the columns match that
  category's import template; 20,000 rows max) and `GET /api/v1/sourcing/offers/export.csv?state=&supplier_id=`
  (this organization's prices only). CSV is UTF-8 with BOM, sent as an attachment, `Cache-Control: no-store`.
  Text cells starting with `= + - @`, tab or carriage return (or full-width forms) get a leading `'` so they cannot
  run as spreadsheet formulas; numbers stay numbers.
- Audit: `import.created`, `import.published` (counts), `import.cancelled`, `import.expired`, `catalogue.exported`,
  `offers.exported`, `file.expired`.
- Cleanup (`python -m app.jobs cleanup`, daily Cloud Run Job `tsdc-cleanup`): uploads still `pending` after 24 hours
  become `expired` and their object is deleted (completing one then returns 422 `upload_expired`); imports left in
  preview for 7 days expire; staging rows of expired and cancelled imports are deleted.
- Web: **Import** and **Export CSV** on the catalogue page, `/app/catalogue/import` (template, upload, recent imports),
  `/app/catalogue/import/{id}` (row review with filters, import, cancel), and **Export current prices** on Suppliers.

## Organization summary (Phase 3.0)
`GET /api/v1/organization/summary` (any member) returns counts for the dashboard: `members`, `products`,
`approved_products`, `versions_in_review`, `suppliers`, `current_prices`, `imports_waiting`,
`customers` and `sites` (active). Counts are for the active
organization only and never include another tenant's data.

## Customers and contacts (Phase 3.1)
- `GET /api/v1/customers?q=&state=active|archived|all&limit=&cursor=` lists customers A to Z (keyset cursor on
  name). `q` matches name, email, phone, city, GSTIN and any contact's name, email or phone.
- `POST /api/v1/customers` creates a customer, optionally with `primary_contact`. Only `name` is required;
  `customer_type` is residential, commercial, industrial, institutional or government; `country_code` defaults to IN.
  If another customer in the organization has the same email or GSTIN the answer is 409 `duplicate_customer` with
  `existing_customer_id` and `existing_customer_name`; repeat with `?force=true` to save anyway.
- `GET/PATCH /api/v1/customers/{id}`. Customers are archived (`status: archived`), never deleted.
- Contacts: `POST /customers/{id}/contacts`, `PATCH` and `DELETE /customers/{id}/contacts/{contact_id}`. The first
  contact becomes the main contact; at most one main contact per customer (database index). Removing the main
  contact promotes the oldest remaining one.
- `GET /api/v1/customers/export.csv` (not viewers) is audited as `customers.exported`.
- Writers: owner, admin, sales, engineer. Every member can read. Audit metadata names changed fields only, never
  emails or phone numbers.

## Sites (Phase 3.2)
- `GET /api/v1/sites?q=&customer_id=&state=&limit=&cursor=` lists sites A to Z with `customer_name`. `q` matches
  site name, city, address, PIN code, consumer number and customer name.
- `POST /api/v1/customers/{id}/sites` creates a site (409 `customer_archived` if the customer is archived).
  `GET/PATCH /api/v1/sites/{id}`; sites are archived, never deleted.
- Decimal fields (`latitude`, `longitude`, `sanctioned_load_kw`, `monthly_consumption_kwh`, `roof_area_m2`,
  `building_height_m`) are accepted as numbers or strings, rounded half-up to the column's places (6 for
  coordinates, 3 for kW and kWh, 2 for metres), and returned as exact strings. Unknown values are `null`, never 0.
- Latitude and longitude must be given together (422 `invalid_location`). `timezone` defaults to Asia/Kolkata.
- `grid_connection_type` is `lt` or `ht`; `supply_phase` is `single` or `three`; `roof_type` is one of rcc_flat,
  metal_sheet, tiled, asbestos, ground, carport, other.

## Projects (Phase 3.3)
- `GET /api/v1/projects?q=&state=&customer_id=&site_id=&limit=&cursor=` lists projects newest first (by number).
  `state` is `open` (draft, active, on hold; the default), `all`, or one status. `q` matches project, customer and
  site name, city, and `PRJ-0012` style numbers. The cursor is the last number seen.
- `POST /api/v1/projects` takes `site_id`, optional `name`, `system_type` (grid_tied, hybrid, off_grid), `notes`
  and `assumptions`; the customer comes from the site. It creates revision 1 as a draft. 409 `site_archived` if
  the site or its customer is archived. Numbers are per organization (`PRJ-0001`), allocated under a row lock.
- `GET/PATCH /api/v1/projects/{id}`: name, system type, status, notes. The response carries the revision history
  and the current revision (the open one, else the latest) with its estimate.
- Revisions: `POST /projects/{id}/revisions` starts the next revision as a copy of the latest (409
  `open_revision_exists`). `PATCH /projects/{id}/revisions/{n}` autosaves `{lock_version, assumptions}`; a stale
  `lock_version` gets 409 `revision_conflict` with `details.current_lock_version`, a non-draft gets 409
  `revision_locked`. `POST .../{n}/submit` (needs a capacity, 422 `capacity_required`), `.../{n}/return` and
  `.../{n}/release {note}`; return and release need owner, admin or engineer. Releasing supersedes the previous
  release. Released and superseded revisions are immutable, enforced again by a database trigger.
- Assumptions are exact decimal strings; an omitted field takes its default, an explicit `null` clears it.
- The estimate (annual, monthly and 25-year generation, savings, capex, payback, inverter size, roof needed,
  share of monthly use) is a first guide only; the Phase 5 engine replaces it before proposals are issued.
- Autosaves are not audited one by one; creation, status changes and every workflow step are.

## Roof layout (Phase 4.1)
- `GET /api/v1/projects/{id}/revisions/{n}/design` returns `{project_id, revision_number, lock_version, editable,
  design, analysis}`. A revision saved before Phase 4 returns an empty design.
- `PUT` the same path with `{lock_version, design}` (writers only, drafts only). It shares `lock_version` with
  the assumptions autosave: a stale version gets 409 `revision_conflict`, a non-draft 409 `revision_locked`.
  A catalogue module is sent as `module.product_id` plus `module.spec_version_id`. The server reads length,
  width, power and name from that datasheet version on every save, ignoring the numbers sent; the version
  must be approved (or retired, so older drafts keep working). Errors: 422 `module_version_required` (only one
  of the two ids), `unknown_product` (not visible to the tenant), `not_a_module`, `module_not_approved`,
  `module_size_missing`. A module without ids is a generic size typed by the designer.
- The design document and its rules are described in ADR-0002. Structural problems (fewer than three
  vertices, unknown fields, duplicate ids, numbers out of range) are 422; rule breaks are saved and listed in
  `analysis.issues` (`outside_roof`, `in_setback`, `on_obstacle`, `near_obstacle`, `modules_overlap`,
  `roof_outline_invalid`, `obstacle_outline_invalid`, `obstacle_outside_roof`, `setback_missing`,
  `module_missing`), at most 200 listed, with the full count in `issue_count`.
- When modules are placed and the module power is known, saving sets the revision's `capacity_kwp`.
- Sending a revision for review fails with 422 `design_has_issues` while any issue remains.

## String checks (Phase 5)
- `POST /api/v1/projects/{id}/revisions/{n}/string-checks` (writers) runs a check and returns 201 with the saved
  run. Body: `{method?, inverter_product_id, inverter_spec_version_id, inverter_count, mppts: [{mppt,
  modules_per_string, strings}], conditions: {min_cell_temp_c, max_cell_temp_c, note?}}`. Both temperatures must
  be present; send `null` for unknown, which gives `incomplete`. The module comes from the revision's roof layout.
  Allowed on any revision status, because it never changes the revision.
- Errors: 422 `module_missing` (no module in the layout), `unknown_product`, `module_version_required`,
  `module_not_approved` style datasheet errors for the inverter, and `not_an_inverter` (only string and hybrid
  inverters). A finding is not an error: a failed check is a 201 with `status: "fail"`.
- `status` is `pass`, `warning`, `incomplete`, `fail` or `unsupported`. Each finding has `rule_id`, `severity`
  (`info`, `warning`, `fail`, `incomplete`), `title`, `explanation`, `remediation`, `mppt` and `trace` (the
  formula and the numbers used). The run also returns `input_snapshot`, `outputs`, `assumptions`,
  `engine_version`, `ruleset_id`, `ruleset_version`, `request`, `origin` (`api` or `batch`) and `rerun_of`.
- `GET /api/v1/projects/{id}/string-checks` lists the newest 50 runs of all revisions (summaries);
  `GET .../string-checks/{run_id}` returns one run. Any member can read.
- Runs are append-only: the database rejects UPDATE and DELETE on `calculation_runs`.

## Bills of materials (Phase 6)
Prefix `/api/v1/projects/{id}`. Writers (owner, admin, sales, engineer) change; any member reads.
- `POST /revisions/{n}/boms` `{currency_code?, region_code?, notes?}` builds a draft from the roof layout (module
  line) and the newest string check of that revision (inverter line). Currency falls back to the project's; 422
  `currency_required` if neither exists; 409 `bom_draft_exists` if the revision already has a draft.
- `GET /boms` lists summaries; `GET /boms/{bom_id}` returns the BOM with lines, `quoted` (the chosen unit price as
  quoted) and `price` (net, tax and gross; null until the tax rate, and exchange rate if needed, are set), totals
  with `tax_by_rate`, `issues` (each with `code`, `message`, `line_id`, `blocking`) and `editable`.
- Draft edits all take `lock_version` and return the BOM: `PATCH /boms/{id}`, `POST /boms/{id}/lines`
  `{product_id, spec_version_id, quantity, unit_code, notes?}`, `PATCH /boms/{id}/lines/{line_id}` (quantity,
  unit, `spec_version_id`, `price_source` with `supplier_offer_id` or `manual_unit_price` + `manual_currency_code` + `manual_price_reference`,
  `tax_rate_percent`, `fx_rate` + `fx_source`, notes), `DELETE /boms/{id}/lines/{line_id}?lock_version=`,
  `POST /boms/{id}/tax` `{tax_rate_percent, category_code?}`, `DELETE /boms/{id}?lock_version=`.
  409 `bom_conflict` on a stale lock version, 409 `bom_locked` on a released BOM.
- `GET /boms/{id}/lines/{line_id}/offers` lists the organization's offers for the line's product with dates,
  lead time, availability and whether each is current.
- `POST /boms/{id}/release` `{lock_version}`: 422 `bom_has_issues` (details list the blocking issues) or the
  released BOM. Issue codes: `bom_empty`, `module_missing`, `module_mismatch`, `string_check_missing`,
  `string_check_not_passed`, `string_check_stale`, `inverter_mismatch`, `line_version_not_approved`,
  `price_missing`, `fx_rate_missing`, `offer_not_current`, `tax_rate_missing`. Release supersedes the previous
  released BOM of the revision.
- `POST /boms/{id}/copy` makes a new draft from a released BOM (409 `bom_draft_exists` if one is open).

## Documents and branding (Phase 6)
- `POST /api/v1/projects/{id}/boms/{bom_id}/documents` `{kind: proposal_pdf | bom_pdf | bom_xlsx}` (writers)
  renders from the released BOM's frozen data and returns 201 with the document; 409 `bom_not_released` for a
  draft. Files are never overwritten; making one again adds a new document.
- `GET /api/v1/projects/{id}/documents` lists documents; `GET .../documents/{doc_id}/download` returns
  `{url, filename}`, a short-lived signed URL. Any member.
- `GET /api/v1/organization/branding` (any member) and `PUT` (owner, admin) with `display_name`,
  `primary_color`, `accent_color` (`#RRGGBB`), `contact_email`, `contact_phone`, `address`, `logo_file_id`.
  The logo is a ready stored file with purpose `branding_logo` (PNG or JPEG, 2 MB); otherwise 422 `invalid_logo`.


## Plans and billing (Phase 7)
Limits are checked on the server. Adding a member or invitation, opening or reopening a project, and making a
document return **402 `plan_limit_reached`** when the plan is full; `details` has `limit` (`members`,
`active_projects`, `documents_per_month`), `allowed`, `used` and `plan`. Pending invitations count as members;
projects in `draft`, `active` or `on_hold` count as active; documents count per UTC calendar month. A company
with no subscription gets the default plan's limits; with no default plan nothing is limited.
- `GET /api/v1/organization/billing` (any member): `source` (`subscription`, `default_plan`, `unlimited`), `plan`,
  `subscription`, `open_checkout`, `limits` (`{allowed, used}` each), active `plans`, `payments` (owners and admins
  only, otherwise null), `provider`, `test_mode`, `trial_available`.
- `POST /api/v1/organization/billing/subscribe` `{plan_code}` (owner, admin) returns `{billing, checkout_url}`.
  Free plans and a company's first trial start at once (`checkout_url` null); paid plans open a checkout and
  start only when the provider confirms payment. 409 `already_on_plan`; 409 `downgrade_at_period_end` when moving
  from an active paid plan to a free one (cancel instead). A new choice replaces an unfinished checkout.
- `POST /api/v1/organization/billing/cancel` `{lock_version}` (owner, admin): the plan ends at the end of the
  period. 409 `subscription_conflict` on a stale lock version.
- `POST /api/v1/organization/billing/test-checkout/{subscription_id}` `{outcome: paid | failed}`: test provider
  only, never in production (404). Sends a signed webhook through the normal path.
- `POST /api/v1/billing/webhooks/{provider}`: no session, no CSRF, body up to 256 KB. The provider adapter checks
  the signature and its timestamp (test provider: header `X-TSDC-Signature: t=<unix>,v1=<HMAC-SHA256 hex of
  "t.body">`, 300 s tolerance). 400 with `signature_missing`, `signature_invalid`, `signature_expired`,
  `payload_invalid` or `event_id_reused` (same event id, different body). Each event is stored before it is
  processed; a repeat returns 200 `{status: "duplicate"}`. Events for unknown subscriptions or with an amount that
  does not match the plan are stored as `ignored` for review.
- Event types (provider-neutral): `checkout.completed`, `invoice.paid`, `invoice.payment_failed` (past due; 7-day
  grace after the period end), `subscription.cancelled`.
- `python -m app.billing.admin sweep` (task `billing.sweep`) ends trials, applies cancellations, expires old
  checkouts and past-due plans after the grace period. `reconcile` compares payments with the provider's records.

## Platform administration (Phase 7)
Prefix `/api/v1/platform`. Only the configured `PLATFORM_OWNER_EMAIL` may use an active `platform_owner` row
in `platform_admins`; the database permits at most one active platform owner. Everyone else
gets 404. Admins are granted from the command line only: `python -m app.billing.admin create-owner`
makes the `PLATFORM_OWNER_EMAIL` login (no company attached) and grants it in one step; the password is typed
at the prompt or piped on stdin, never passed as an argument. `reset-owner-password` sets a new one and ends
every existing session. `grant-admin <email>` grants an account that already exists (`revoke-admin` to remove).
Web: `/admin` redirects to the console at `/app/platform` (sign-in first if needed).
- `GET /me`; `GET /plans`; `POST /plans` (a draft: code, name, description, currency, price, interval, trial
  days, limits, sort order); `PATCH /plans/{id}`: price, currency, interval and limits are fixed once a plan is
  active (409 `plan_frozen`); `status` `active` or `retired` (409 `plan_retired` to reactivate); `is_default`
  (active plans only; one default; 409 `plan_is_default` before retiring it).
- `GET /organizations?q=` with plan, subscription and usage; `POST /organizations/{id}/subscription`
  `{plan_code, days, note}` gives a plan without payment (pilots, partners); it ends after `days`.
- `GET /payment-events` (latest 100); `GET /billing/reconcile?days=35`.
- `GET /overview`: company and user counts, current subscriptions (paying, trial, past due, granted),
  captured charges in the last 30 days per currency, failed payments, and the five newest companies.
- `PATCH /organizations/{id}/status {status: active|suspended, reason}`: a suspended company's members lose
  access on their next request (tenant context checks `organizations.status`); its plan is **not** cancelled.
  409 `organization_closed` for closed companies.
- `GET /users?q=&status=` (newest 200, with companies, roles and last-seen time);
  `PATCH /users/{id}/status {status: active|disabled, reason}` (disabling ends every session; only active and
  disabled accounts can be switched; 409 `cannot_change_self`); `POST /users/{id}/sign-out` ends every session.
- `GET /activity?limit=50&cursor=&action=&organization_id=`: every company's audit events, newest first.
  `action` is a prefix (`platform.`, `billing.`); pass `next_cursor` back as `cursor`.
- Audit actions: `platform.owner_created`, `platform.owner_password_reset`, `platform.organization_suspended`,
  `platform.organization_reactivated`, `platform.user_disabled`, `platform.user_enabled`,
  `platform.user_signed_out`. The owner's actions on other companies or accounts set
  `audit_events.acting_as_platform`, and a suspended company sees the event in its own activity log.

## Inventory (Phase 7)
Prefix `/api/v1/inventory`. Any member reads; owner, admin, warehouse and procurement post. Quantities have three
decimals. Stock changes only by posting a movement; the database refuses anything that would take a warehouse
below zero (409 `insufficient_stock`) and never lets a movement be edited or deleted.
- `GET/POST /warehouses` (`code` upper-case letters, digits and `-`, unique per company), `PATCH /warehouses/{id}`
  (name, city, state, `is_active`; 409 `warehouse_has_stock` when closing one that holds stock).
- `GET /items?q=&include_inactive=`, `GET /items/{id}`: each item with `on_hand`, `balances` per warehouse and
  `below_reorder`. `POST /items` `{product_id?, sku, name?, unit_code, reorder_level?}` (a catalogue product the
  company can see, or a name; 409 `item_exists` for a repeated SKU or product); `PATCH /items/{id}` (name, reorder
  level, `is_active`).
- `POST /movements` `{warehouse_id, item_id, kind: receipt | issue | adjustment, quantity, unit_cost?,
  currency_code?, reference?, note?, idempotency_key?}`: receipts and issues take a positive quantity; adjustments
  are signed and need a `note`; cost only on receipts.
- `POST /transfers` `{item_id, from_warehouse_id, to_warehouse_id, quantity, ...}` posts both legs or neither.
- `POST /movements/{id}/reverse` `{note}` adds a reversal that exactly undoes the movement (both legs for a
  transfer). 409 `already_reversed`, `cannot_reverse_reversal`, or `insufficient_stock`.
- Posting endpoints return `{movements, replayed}`; sending the same `idempotency_key` again returns the first
  result with `replayed: true` instead of posting twice.
- `GET /movements?item_id=&warehouse_id=&cursor=&limit=` lists the ledger newest first, with the running
  `balance_after` and `reversed_by_id`.

## Purchasing (Phase 7.5)
Prefix `/api/v1/procurement`. Any member reads. Owner, admin, engineer, sales, procurement and warehouse raise
requests; only owners and admins approve or reject; owner, admin and procurement handle quotes and orders; owner,
admin, procurement and warehouse receive deliveries. Quantities have three decimals and prices six, as strings.
- Requests: `GET /requests?status=open|draft|submitted|approved|rejected|ordered|cancelled|all`,
  `POST /requests {title, needed_by?, project_id?, notes?, lines: [{item_id, quantity, note?}]}` (numbered `PR-0001`
  per company), `GET /requests/{id}`, `PATCH /requests/{id}` (drafts only, 409 `not_draft`; `lines` replaces all).
  `POST /requests/{id}/submit | /approve {note?} | /reject {note} | /cancel {note?}`. An admin cannot approve their
  own request (403 `own_request`); the owner can. Requesters can change and cancel only their own requests.
- The request detail returns each line with stock `on_hand` and the quantity already `ordered`, every supplier
  quote with its prices, line totals and total, and `best_quote_id` per line (lowest unit price, only when all
  received quotes share one currency).
- Quotes: `POST /requests/{id}/quotes {supplier_id}` (request submitted, approved or ordered; 409 `quote_exists`),
  `POST /quotes/{id}/record {currency_code, valid_until?, supplier_reference?, lines: [{request_line_id,
  unit_price, lead_time_days?}]}` (lines not quoted are left out; can be corrected until an order is raised from
  it, then 409 `quote_ordered`), `POST /quotes/{id}/decline`. Quotes are this company's prices only: they are
  never stock and never change catalogue offers.
- Orders: `POST /quotes/{id}/order {warehouse_id, expected_date?, notes?, idempotency_key?}` (request must be
  approved, 409 `not_approved`; one order per quote; the request becomes `ordered`), or a direct
  `POST /orders {supplier_id, warehouse_id, currency_code, lines: [{item_id, quantity, unit_price}],
  idempotency_key?}` (numbered `PO-0001`). `GET /orders?status=open|...|all`, `GET /orders/{id}` (lines with
  received and outstanding quantities, deliveries), `PATCH /orders/{id}` (drafts only).
  `POST /orders/{id}/issue`, `/cancel {note}` (draft or issued with nothing received), `/close {note}` (close a
  part-received order short).
- `POST /orders/{id}/receive {warehouse_id?, reference?, note?, lines: [{line_id, quantity}], idempotency_key?}`
  posts one stock receipt per line at the order price (reference defaults to the PO number). More than is
  outstanding is 409 `over_receipt`; an order that is not issued is 409 `order_not_open`. The order moves to
  `partially_received` or `received` by itself. Reversing such a receipt in Inventory takes it off the order too.
- Audit: `procurement.request_created|updated|submitted|approved|rejected|cancelled`,
  `procurement.quote_requested|recorded|declined`, `procurement.order_created|updated|issued|cancelled|closed|
  received`.
- Web: Stock → **Purchasing** (`/app/purchasing`, tabs for requests and orders), request page with approval and
  the quote comparison, order page with issue, receive, close or cancel, and deliveries.

## Razorpay (Phase 7 follow-up)
`PAYMENT_PROVIDER=razorpay` with `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` and `PAYMENT_WEBHOOK_SECRET` (the app
refuses to start without all three; `rzp_live_` keys only in production, and production needs them).
- Choosing a paid plan creates a Razorpay plan the first time (remembered in `provider_plans`) and a Razorpay
  subscription with our subscription id in `notes.subscription_ref`; `checkout_url` is Razorpay's hosted
  `short_url`. Choosing again cancels the old link at Razorpay first.
- Webhook: `POST /api/v1/billing/webhooks/razorpay`. `X-Razorpay-Signature` (HMAC-SHA256 of the body with the
  webhook secret) and `X-Razorpay-Event-Id` are required; events older than `RAZORPAY_MAX_EVENT_AGE_HOURS`
  (72) are refused. `subscription.charged` (first) → `checkout.completed`, later charges → `invoice.paid`,
  `subscription.pending`/`halted` → `invoice.payment_failed`, `subscription.cancelled`/`completed` →
  `subscription.cancelled`; other events are stored and ignored. Amounts arrive in paise.
- Cancelling in the app cancels at Razorpay at the end of the cycle; replacing a plan (new paid plan, trial or a
  platform grant) cancels the old Razorpay subscription at once. If Razorpay cannot be reached the change is
  refused with 502 `payment_provider_unavailable` and nothing changes.
- Reconciliation lists Razorpay payments that belong to an invoice (subscription charges).

## TSD stock (Phase 7 follow-up)
TSD is Tanish Solar Design. This feature was called "JNM stock" until migration 0020, which renamed its
tables, column, constraints and the `jnm_inventory` price source to `tsd_*`. Audit events written before
then keep their `jnm_stock.*` action names (the log is append-only); new ones use `tsd_stock.*`.
`/app/jnm-stock` redirects to `/app/tsd-stock`.
- `GET /api/v1/tsd-stock/status` → `{available, is_source}` for the active company.
- `GET /api/v1/tsd-stock?q=&product_id=`: shared, active TSD items linked to a catalogue product, with on-hand
  totals and the partner price (INR, before tax; `null` = stock only). 403 `tsd_stock_not_granted` without
  access.
- TSD's own company (owner or admin) sets `shared` and `partner_price` on `PATCH /api/v1/inventory/items/{id}`
  (403 `not_tsd_source` elsewhere; 422 `product_required` for items without a catalogue product).
- Platform (404 for non-admins): `GET /api/v1/platform/tsd-stock` (source, counts, companies, history);
  `PUT /api/v1/platform/tsd-stock/source {organization_id|null}`; `POST /api/v1/platform/tsd-stock/companies/{id}/grant
  {note?}` (409 `already_granted`); `POST …/{id}/revoke` (404 `not_granted`). All audited.
- BOMs: `GET …/lines/{id}/offers` also lists TSD stock (`kind: "tsd_inventory"`, `id` = TSD item, `on_hand`).
  `PATCH` a line with `{price_source: "tsd_inventory", tsd_item_id}` (422 `unknown_tsd_item`). New lines start
  on TSD stock when it is in INR, has enough on hand and is cheaper than the best before-tax offer. Issues:
  `tsd_stock_unavailable` (access revoked or item no longer shared or priced; blocks release) and
  `tsd_stock_short` (warning). Release freezes the price with `source_type` `tsd_inventory`.

## Supplier marketplace (ADR-0004)
Suppliers register themselves and sell to companies. The platform collects each payment, keeps its margin, and
pays the supplier after delivery. Organizations have a `kind`: `company` or `supplier` (`/auth/me` memberships
carry `organization_kind`). Every existing company endpoint returns 403 `company_only` to supplier accounts;
supplier endpoints return 403 `supplier_only` to companies. Team management (`/organization/members`,
`/organization/invitations`) works for both. Amounts are INR strings with two decimals; rates are basis points
(300 = 3 %).

**Supplier** (`/api/v1/market/supplier`; selling actions need owner, admin or sales):
- `POST /register` (no session): the sign-up fields plus `legal_name`, `gstin` (15 characters), `contact_phone`,
  `address` and `about?`. Returns `MeOut` and signs the user in. 409 `gstin_taken` (one account per GSTIN).
  The new supplier starts `pending`.
- `GET /profile`, `PATCH /profile` (owner or admin). A `rejected` profile goes back to `pending` when saved.
  409 `gstin_locked` after approval. `GET /summary` returns dashboard counts and the payout for the last 30 days.
- `GET /products?q=` searches released shared-catalogue products. `GET /listings` lists the supplier's own.
  `POST /listings {product_id, unit_price, gst_rate_bps, min_order_qty?, stock_qty?, lead_time_days?, note?}`
  returns 409 `supplier_not_approved` or `listing_exists`, and 422 `product_not_listable`.
  `PATCH /listings/{id}` also accepts `status: active|paused`.
- `GET /rfqs?state=open|all` and `GET /rfqs/{id}` show only requests this supplier was invited to (404
  otherwise), never another supplier's proposal, and not the company name.
- `PUT /rfqs/{id}/proposal {valid_until, lead_time_days?, note?, lines: [{rfq_line_id, unit_price,
  gst_rate_bps}]}` creates or replaces the proposal while the RFQ is open: 409 `rfq_closed` or
  `proposal_final`; 422 `invalid_lines`. `POST /rfqs/{id}/proposal/withdraw` withdraws it.
- `GET /orders?status=` and `GET /orders/{id}` show paid orders only. Each has the supplier's own prices,
  `goods_amount`, `goods_gst`, `tcs_amount`, `tds_amount` and `payout_amount`, never the margin or the company's
  total.
- Order actions: `POST /orders/{id}/accept` (paid → accepted); `POST /orders/{id}/decline {reason}` (full
  refund to the company); `POST /orders/{id}/ship {note?}` (accepted → shipped).

**Company** (`/api/v1/market`; buying needs owner, admin or procurement; receiving also allows warehouse;
every member can read):
- `GET /listings?q=&product_id=&supplier_id=&limit=&offset=` lists approved suppliers' active listings at
  **one `price`** per unit before GST, with the margin included. `GET /suppliers` is the approved-supplier
  directory. `GET /products?q=` searches products for RFQs.
- `POST /orders {supplier_id, items: [{listing_id, quantity}], delivery_address, contact_name, contact_phone,
  note?}` places an order with one supplier and returns a `payment_url`: 422 `below_minimum` or
  `listing_unavailable`; 409 `supplier_not_approved`; 502 `payment_provider_unavailable`. The payment link
  lasts 2 days.
- `GET /orders`, `GET /orders/{id}` return lines with `price` and `amount`, plus `subtotal`, `gst` and `total`.
- `POST /orders/{id}/cancel {reason}`: before payment it closes the link; when paid but not yet accepted it
  refunds in full; otherwise 409. `POST /orders/{id}/confirm-delivery` (shipped or disputed → delivered, then
  the payout is sent). `POST /orders/{id}/dispute {note}` (accepted or shipped → disputed; the money is held).
- `POST /orders/{id}/test-pay {outcome: paid|expired}` works only with the built-in test provider, outside
  production.
- RFQs:
  - `POST /rfqs {title, delivery_location, needed_by?, closes_at (1 hour to 60 days ahead), note?, lines:
    [{product_id, quantity, note?}], supplier_ids?}` invites every approved supplier when `supplier_ids` is
    null.
  - `GET /rfqs`, `GET /rfqs/{id}` show the proposals at the company's prices (`price`, `subtotal`, `gst`,
    `total`).
  - `POST /rfqs/{id}/close`: on an open request it stops new proposals; on an awarded one it finishes the
    request and marks the remaining proposals `lost`. `POST /rfqs/{id}/cancel` works only while open or
    closed.
  - `POST /proposals/{id}/accept {delivery fields}` turns the proposal into an order (409 `proposal_state` or
    `proposal_expired`) and marks the RFQ `awarded`. Other proposals stay open, so lines can be split between
    suppliers.
- `POST /webhooks/{provider}` takes no session; the signature is checked. Razorpay events `payment_link.paid`,
  `payment_link.expired` and `payment_link.cancelled` are handled, and the rest are stored and ignored. Each
  event is stored once in `market_payment_events`. The amount must equal the order total (422
  `amount_mismatch`).

**Platform owner** (`/api/v1/platform/market`; 404 for everyone else):
- `GET /summary`, `GET /settings`, `PUT /settings {commission_bps, fee_gst_bps, gst_tcs_bps,
  income_tax_tds_bps, auto_release_days}`. New rates apply to new orders only.
- `GET /suppliers?status=`, `PATCH /suppliers/{id} {status: approved|rejected|suspended, note}` (a note is
  required to reject or suspend), and `PUT /suppliers/{id}/payout-account {account_id|null}` (Razorpay Route
  `acc_...`).
- `GET /orders?status=` returns the full split for each order. `POST /orders/{id}/refund {reason}` works only
  before the supplier is paid. `POST /orders/{id}/release` closes a dispute in the supplier's favour or retries
  a failed payout.

**Order states:** `awaiting_payment` → `paid` → `accepted` → `shipped` → `delivered` → `settled`. An order can
also end `cancelled` or `refunded`, or pass through `disputed`.

**Daily sweep** (`python -m app.jobs market`):
- Cancels unpaid orders whose link expired.
- Closes RFQs past `closes_at`.
- Marks shipped orders delivered after `auto_release_days`.
- Retries failed payouts.

**Audit:** `market.*` actions. Each event goes to the actor's own organization, and its metadata never holds
the other side's numbers.

## Leads (migration 0023)
A lead is an enquiry for a solar system, worked through a pipeline until it is won or lost. Leads are private
to one company. Every member can read them. Owner, admin, sales and engineer can add and work them. Owner and
admin can delete a lead and run the public enquiry form. Numbers are per company (`LD-0001`); decimals are
exact strings.

**Stages:** `new` → `contacted` → `site_visit` → `proposal` → `negotiation`, then `won` or `lost`. Any stage can
be chosen directly. Losing needs `lost_reason` (422 `lost_reason_required`). Closing a lead clears its
follow-up. Reopening clears `closed_at` and `lost_reason`.

Signed-in endpoints (`/api/v1/leads`):
- `GET ?q=&stage=open|closed|all|<stage>&assigned=me|unassigned|<user_id>&source=&priority=&due=overdue|today|none&sort=follow_up|newest|updated&limit=&offset=`
  returns `{items, total, next_offset}`. `q` matches name, company, email, city, phone digits or `LD-n`.
  `due=today` means due before midnight India time, overdue included.
- `GET /board?q=&assigned=&priority=` returns the open stages, each with a count, the summed
  `estimated_value`, and up to 50 cards (earliest follow-up first).
- `GET /summary` returns open counts and value, overdue follow-ups and those due later today, unassigned
  leads, and leads new this week. Wins, losses, win rate and counts by source cover the last 90 days.
- `POST` (`LeadIn`, `?force=true`). An open lead with the same phone number (last 10 digits) or email returns 409
  `duplicate_lead` with `existing_lead_id` and `existing_lead_code`. `assigned_to` must be an active member
  (422 `invalid_assignee`). Follow-up times must carry a time zone.
- `GET /{id}` returns the lead with its history, newest first. `PATCH /{id}` (`?force=true`): name,
  customer_type, source and priority cannot be cleared. Planning a follow-up on a closed lead returns 409
  `lead_closed`.
- `DELETE /{id}` (owner or admin) erases the lead and its history. A converted lead returns 409 `lead_converted`.
- `POST /{id}/stage {stage, lost_reason?, note?}`. A converted lead stays `won` (409 `lead_converted`).
- `POST /{id}/activities {kind: call|whatsapp|email|meeting|site_visit|note, body, next_follow_up_at?}`:
  - Any kind except `note` sets `last_contacted_at` and moves a `new` lead to `contacted`.
  - `next_follow_up_at`, when sent, replaces the follow-up; `null` clears it.
- `POST /{id}/convert {customer_id?, create_project=true}` (`?force=true`) runs in one transaction:
  - It makes the customer from the lead, with the person as its primary contact, or uses `customer_id`.
  - It adds a site at the lead's address, with the units and roof type.
  - If asked, it starts a draft project with the lead's capacity and system type. The plan's project limit
    applies.
  - It marks the lead won and links all three.
  - Errors: 409 `already_converted`, `lead_lost`, `customer_archived`; 409 `duplicate_customer` with
    `existing_customer_id` when an active customer has the same phone or email.
- `GET /export.csv` (everyone except viewers; audited).
- `POST /import {csv, dry_run=true, source}` takes up to 2,000 rows:
  - Columns are matched by common names: name/full name, mobile/phone, email, city, state, pincode, monthly
    bill, kW, budget, remarks and others.
  - Rows that repeat an open lead or an earlier row are counted as `duplicates` and skipped. Invalid rows are
    reported by line.
  - Errors: 422 `missing_name_column`, `too_many_rows`, `invalid_csv`.
- `GET /capture`. `PUT /capture {enabled, intro?, assign_to?}` (owner or admin) creates the form key the
  first time. `POST /capture/rotate` (owner or admin) issues a new key; the old link stops working.

**Public enquiry form** (`/api/v1/public/lead-forms/{key}`; no session; the web page is `/enquire/{key}`):
- `GET` returns `{organization_name, intro}`. It returns 404 when the key is unknown, the form is disabled,
  or the company is suspended.
- `POST {name, phone, email?, city?, postal_code?, customer_type?, monthly_bill?, message?, website?}`
  answers 202 `{status: "received"}` in every accepted case:
  - A new lead is created with source `web_form`, given to the form's `assign_to`.
  - If an open lead has the same phone number, an `enquired_again` entry is added to it instead.
  - If the `website` honeypot is filled, nothing is saved.
- Limits: 5 enquiries an hour per IP address and 500 a day per company (429 `too_many_enquiries`). The IP
  address is cleared after 30 days.

**Audit:** `lead.created`, `lead.updated` (`fields`), `lead.assigned`, `lead.stage_changed` (`stage`),
`lead.activity_logged` (`kind`), `lead.converted`, `lead.deleted` (`number`), `leads.exported`,
`leads.imported`, `lead_form.updated`, `lead_form.rotated`. Metadata never carries names, phone numbers,
emails or notes. `lead_activities` rows never change (trigger).
