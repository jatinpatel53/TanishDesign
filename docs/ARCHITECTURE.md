# System Architecture

## 1. Architectural decision
Use a **modular monolith** initially. One deployable backend with strict module boundaries is simpler to build, test and operate than premature microservices. Split services only when load, team ownership or deployment isolation justifies it.

## 2. Technology baseline
- Frontend: Next.js (App Router, `output: "standalone"`), React, TypeScript, Tailwind CSS.
- 2D: Konva.js (or equivalent evaluated editor library).
- 3D: Three.js / React Three Fiber in a later phase.
- Backend: Python 3.13, FastAPI, Pydantic, SQLAlchemy 2.x, Alembic, psycopg 3.
- Database: PostgreSQL 16 (Cloud SQL for PostgreSQL in hosted environments; `postgres:16` container locally).
- Background work: `TaskDispatcher` adapter. Locally runs inline; hosted uses Cloud Tasks for short async tasks and
  Cloud Run Jobs for long work (engineering batches, imports, document generation). No Redis/Celery at first.
- Object storage: `BlobStore` adapter over Google Cloud Storage (private buckets, V4 signed URLs); `fake-gcs-server`
  emulator locally.
- Hosting: Google Cloud, `asia-south1` (Mumbai). See `docs/adr/ADR-0001-google-cloud-hosting.md`.
  - `tsdc-web` and `tsdc-api` are separate Cloud Run services; migrations run as the `tsdc-migrate` Cloud Run Job.
  - Images in Artifact Registry; secrets in Secret Manager; logs in Cloud Logging.
- CI/CD: GitHub Actions for lint, type checks, unit/integration tests, migration checks, dependency/security scans
  and image build; deploy via Workload Identity Federation (no service-account key files).
- Observability: structured JSON logs to stdout (Cloud Logging fields `severity`, `logging.googleapis.com/trace`),
  Error Reporting, Cloud Monitoring metrics and uptime checks.

### Google Cloud runtime view
```
Browser ──HTTPS──> Cloud Run: tsdc-web (Next.js)
   │                    │ server-side fetch
   └──HTTPS──> Cloud Run: tsdc-api (FastAPI) ──unix socket──> Cloud SQL (PostgreSQL 16, private IP)
                        │        │
                        │        ├── Cloud Storage (private buckets: files, exports)  via signed URLs
                        │        ├── Secret Manager (env injection at deploy)
                        │        └── Cloud Tasks ──> tsdc-api /internal/tasks/*  (OIDC-authenticated)
                        └── Cloud Run Jobs: tsdc-migrate, tsdc-engine-batch, tsdc-export
```

## 3. Logical modules
1. identity: users, sessions, memberships, roles, permissions.
2. tenancy: organizations, branding, plans and tenant context.
3. catalogue: categories, manufacturers, products, typed specs, versions, approvals.
4. sourcing: suppliers, offers, regions, tax and currency data.
5. inventory: warehouses, stock balances, movements.
6. CRM: customers, contacts and sites.
7. projects: projects, revisions, roof geometry and design objects.
8. engineering: rulesets, calculation runs, validation results and approvals.
9. documents: files, templates, released document artifacts.
10. BOM: BOM headers/lines, quantity provenance and price snapshots.
11. procurement: quotes, purchase orders and receipts.
12. billing: plans, subscriptions, invoices, payment events.
13. integrations: imports, exports, webhooks and sync jobs.
14. audit: append-only audit events.

## 4. Data flow
Catalogue product creation -> validation -> review -> approved specification version -> selectable in design.
Project draft -> geometry -> engineering run -> warnings/approval -> BOM -> price snapshot -> released proposal/documents.
Supplier offer updates do not mutate released BOM snapshots. Product spec updates create a new version and do not rewrite old project revisions.

## 5. Tenant isolation
- Every tenant-owned table includes organization_id.
- Backend derives organization context from authenticated membership.
- Query services require a tenant context object.
- PostgreSQL Row-Level Security may be added as defense-in-depth; application authorization remains mandatory.
- Platform-wide catalogue records are explicitly marked global and read-only to tenants unless tenant-specific overrides are allowed.
- Cross-tenant tests are required for every module.
- Background jobs carry tenant identity and revalidate authorization at execution.

## 6. API conventions
- `/api/v1/...`; OpenAPI generated from FastAPI.
- UUID identifiers; UTC timestamps.
- Pagination, filtering and sorting are explicit.
- Idempotency keys for imports, payments and order creation.
- Consistent error envelope with machine-readable code and field details.
- Never expose internal storage paths or secrets.
- Rate-limit authentication, exports and expensive operations.

## 7. Engineering boundary
The engineering package must not depend on FastAPI, database sessions, UI state or cloud services. It accepts validated input DTOs and returns typed result objects. It is deterministic and testable offline. Store the engine build/version and ruleset version for every calculation run.

## 8. File storage
- Private Cloud Storage buckets by default (uniform bucket-level access, public access prevention enforced).
- Short-lived V4 signed URLs for authorized upload and download; the API checks tenant authorization before signing.
- Object keys are prefixed by organization: `org/<organization_id>/...`; global catalogue files use `global/...`.
- Validate MIME type, extension and file size; malware scanning for uploads.
- Store metadata and checksum in PostgreSQL; bytes in object storage.
- Do not store datasheet binaries in database rows.

## 9. Scaling
Start with one API Cloud Run service plus Cloud Run Jobs / Cloud Tasks for background work. Cloud Run autoscaling handles load; keep `max-instances` and the DB pool size consistent with Cloud SQL connection limits. Add read replicas, search service, dedicated engineering workers or service extraction only after measuring actual bottlenecks.
