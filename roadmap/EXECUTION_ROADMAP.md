# Project Execution Roadmap

Indicative plan for a small capable team. Timeline is a planning estimate, not a delivery guarantee. Re-estimate after Phase 0 discovery.

## Phase 0 — Discovery and repository baseline (Week 1)
Deliverables:
- Confirm MVP boundaries, target launch jurisdiction(s), supported roof geometries and initial product categories.
- Review starter repository, dependencies, licensing and existing code.
- Architecture decision records (ADRs), threat model, engineering rules register template.
- Development workflow, coding standards, issue tracker and CI.
Exit gate: scope signed off; no unresolved architectural blocker; clean baseline build.

## Phase 1 — Cloud foundation and tenancy (Weeks 2–4)
Deliverables:
- Next.js shell, FastAPI API, PostgreSQL 16, Alembic, task-dispatcher foundation (Cloud Tasks / Cloud Run Jobs).
- Organizations, users, memberships, roles, invitations and tenant context.
- Authentication, audit events, health/readiness endpoints.
- Docker Compose local development; Cloud Run-ready images; GCP dev project + Cloud Run deployment once approved.
Exit gate: tenant A/B isolation tests pass; migrations run from empty DB; CI green.

## Phase 2 — Product information management (Weeks 5–8)
Deliverables:
- Categories, manufacturers, products, specification definitions/versions.
- Datasheet upload, private object storage, checksums.
- Draft/review/approved workflow and audit.
- Supplier records, regional offers and price history.
- CSV/XLSX import staging, validation preview, duplicate detection and transactional publish.
- Admin catalogue UI and search/filter.
Exit gate: imported invalid rows cannot corrupt approved data; approved spec version history is immutable.

## Phase 3 — Customers, sites and projects (Weeks 9–10)
Deliverables:
- Customer/contact/site CRUD.
- Project wizard for grid-tied MVP.
- Project revisions and autosave.
- Country, timezone, units, currency and ruleset selection.
Exit gate: project revision history is reproducible and tenant isolated.

## Phase 4 — 2D design studio (Weeks 11–14)
Deliverables:
- Roof surface geometry, obstacles, setbacks and module placement.
- Dimensioning, snapping, zoom/pan, undo/redo and autosave.
- Layout persistence and preview export.
Exit gate: geometric test suite proves panels remain within permitted boundaries and avoid obstacles/setbacks for supported cases.

## Phase 5 — Engineering engine MVP (Weeks 15–19)
Deliverables:
- Standalone deterministic engine package.
- Catalogue spec adapters and data completeness checks.
- PV module/inverter compatibility and string sizing for supported rulesets.
- Calculation runs, findings, trace and versioning.
- Engineering review/approval workflow.
Exit gate: qualified reviewer signs golden test vectors; no critical calculation test failures.

## Phase 6 — BOM, pricing and documents (Weeks 20–22)
Deliverables:
- BOM generation with provenance and exact product spec versions.
- JNM inventory and supplier offer sourcing model (inventory module may be basic).
- Price snapshots, taxes/currency configuration.
- Branded proposal PDF and BOM PDF/XLSX.
Exit gate: released BOM and proposal do not change when catalogue/prices are later updated.

## Phase 7 — Subscription and commercial foundation (Weeks 23–25)
Deliverables:
- Plans, entitlements, seat/project limits.
- Payment adapter and verified webhook handling.
- Tenant billing view and admin controls.
Exit gate: idempotent webhook tests, entitlement enforcement and reconciliation tests pass.

## Phase 8 — Pilot hardening and launch (Weeks 26–28)
Deliverables:
- Security review, penetration test scope, performance/load tests.
- Backup restore drill, disaster recovery and rollback rehearsal.
- User acceptance testing with pilot EPC/installers.
- Support workflows, terms/privacy docs, onboarding and release notes.
Exit gate: all P0/P1 defects closed or formally risk-accepted; launch checklist approved.

## Phase 9 — Post-MVP expansion
- Hybrid and off-grid engineering.
- 3D scene and roof visualization.
- Advanced cable/protection/earthing calculations.
- Supplier quote workflows, procurement and inventory depth.
- Shading/yield simulation and optional satellite roof extraction.
- Installer mobile experience and IoT monitoring integrations.

## Team suggestion
Minimum practical core: product owner/domain engineer, frontend engineer, backend engineer, solar electrical engineer/reviewer, QA automation. Add UX, DevOps/security and 3D specialist as scope expands. One person may cover multiple roles, but engineering review and QA should not be skipped.
