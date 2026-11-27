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

## Test data
Use synthetic catalogue and customer data in development. Mark fixture product specs as test-only; never allow them to appear in production released designs.
