# Test Strategy

## Layers
1. Unit: domain services, validators, geometry, calculation equations, pricing and entitlement rules.
2. Integration: API + PostgreSQL 16, GCS adapter against `fake-gcs-server`, task dispatcher (inline mode) and migrations.
3. Contract: OpenAPI schema and external payment/storage integrations.
4. End-to-end: tenant onboarding, catalogue approval, project design, engineering, BOM and proposal.
5. Security: tenant isolation, authorization matrix, upload controls, webhook verification, injection and rate limiting.
6. Performance: catalogue search, project loading, engineering queue and document generation.
7. Engineering verification: golden vectors and independent qualified review.

## Required CI gates
- Formatting and lint.
- Static typing.
- Unit and integration tests.
- Migration upgrade test from empty database and previous release.
- Dependency/container scan.
- Frontend production build.
- Backend test suite.
- No secrets scan findings.
- Container images build for `linux/amd64` (Cloud Run).
- E2E smoke test in staging (Cloud Run) before release.

## Tenant isolation (Phase 1.5)
`backend/tests/test_isolation.py` builds two organizations (A and B) plus a user who belongs to both with different
roles, then checks:
- every member and invitation write from Org A against Org B's IDs (and random UUIDs) returns 404 and changes
  nothing in Org B, including its audit log;
- malformed IDs return 404/422, never a server error; switching to a foreign organization returns 404;
- request bodies with unknown fields such as `organization_id` or `user_id` are refused with 422;
- lists in Org A never contain Org B's members, invitations or audit events;
- the role always comes from the active organization (admin in A is only a viewer in B);
- a removed member or a suspended organization loses access on the very next request.
Every new tenant-scoped endpoint must be added to this matrix in the same change.

`scripts/smoke.py` repeats the main journey over HTTP against a running stack (local compose now, Cloud Run
staging later). It uses only the Python standard library and must never be pointed at production.
It also loads the catalogue screens (list, add product, product detail, review queue) and checks that
another tenant gets the not-found page for our product. Since step 2.5 it imports a CSV (preview counts, publish,
engineer refused) and checks that exports escape formulas and never include another tenant's prices.

Browser flows (create product, fill specification, upload datasheet, send for review, return with a note,
approve as a second user, start a new version) were checked by hand in Chrome for step 2.3; the import flow
(template download, wrong file type, upload, row filters, import, export downloads) for step 2.5. Automated
browser tests (Playwright) are planned before Gate B.

## Test data
Use synthetic catalogue and customer data in development. Mark fixture product specs as test-only; never allow them to appear in production released designs.
