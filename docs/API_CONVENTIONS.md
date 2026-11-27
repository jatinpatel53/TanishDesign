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
- The browser always calls the API through the web app's same-origin `/api/*` proxy, because Cloud Run's
  `*.run.app` hosts are different sites and would block the session cookie. A load balancer with path routing
  can replace the proxy once a custom domain exists.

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
- Offers never change products or specifications. JNM inventory will be a separate module, never an offer.
- Audit: `supplier.created`, `supplier.updated`, `offer.created`, `offer.updated`, `offer.replaced` (old and new price).
- Web: **Suppliers** page (`/app/suppliers`, supplier detail with current prices) and a **Supplier prices** section on
  each product page (add price, new price, end now, price history).
