# Tanish Solar Design Cloud — Complete Project Execution Package

**Purpose:** Execution blueprint and Claude Code hand-off package for a cloud-hosted, database-first, multi-tenant solar design SaaS.

**Product decisions**
- Web SaaS hosted on **Google Cloud, Mumbai (asia-south1)**: Cloud Run, Cloud SQL for PostgreSQL 16, Cloud Storage, Secret Manager (see `docs/adr/ADR-0001-google-cloud-hosting.md`). India + international markets.
- Grid-tied, hybrid and off-grid systems.
- 2D and 3D design.
- White-label capable, with Tanish Solar Design as the sole platform operator and TSD inventory as a controlled stock source.
- Global manufacturer catalogue plus TSD-owned products and third-party supplier offers.
- PostgreSQL is the system of record. Google Sheets is not a runtime dependency; optional CSV/XLSX import/export is supported.

## Package contents
- `backend/`: FastAPI API, Alembic migrations, tests, Cloud Run Dockerfile.
- `frontend/`: Next.js web app, Cloud Run Dockerfile.
- `docker-compose.yml`: local stack (PostgreSQL 16, Cloud Storage emulator, API, web).
- `CLAUDE.md`: working rules for Claude Code in this repository.
- `docs/`: product, architecture, engineering, security, data, UX and operational specifications.
- `roadmap/`: phased execution plan, milestones, acceptance gates and release strategy.
- `database/`: logical data model and initial PostgreSQL DDL starter.
- `prompts/`: sequential Claude Code prompts, from repository audit to production readiness.
- `templates/`: catalogue import CSV headers and example data dictionary.
- `operations/`: environment, deployment, backup, incident and release checklists; `GCP_SETUP.md` one-time Google Cloud runbook.
- `roadmap/GCP_BUILD_PLAN.md`: the step-by-step build plan and current status.

## Run it locally
Needs Docker Desktop.
```bash
docker compose up --build
```
- Web: http://localhost:3000 (shows API and database status)
- API docs: http://localhost:8000/api/docs, health: http://localhost:8000/healthz, readiness: http://localhost:8000/readyz
- The `migrate` service runs `alembic upgrade head` first, the same way the `tsdc-migrate` Cloud Run Job does.

Backend tests without Docker need a local PostgreSQL 16; see `CLAUDE.md` for commands.

End-to-end smoke test against the running stack (sign-up, invitation, members, audit log, cross-tenant checks,
file upload, catalogue approval workflow, suppliers and price history, CSV import and export, pages including the catalogue screens, sign-out). It creates throwaway users with random emails and prints PASS/FAIL per check:
```bash
docker compose run --rm --no-deps -v ./scripts:/scripts api python /scripts/smoke.py --web http://web:3000 --api http://api:8000
```

## How to execute
1. Extract this package into a new Git repository.
2. Open the repository root in VS Code and Claude Code.
3. Read `docs/PRODUCT_REQUIREMENTS.md`, `docs/ARCHITECTURE.md`, `docs/ENGINEERING_RULES.md`, and `roadmap/EXECUTION_ROADMAP.md`.
4. Run Prompt 00. Ask Claude to inspect the repository and produce a plan before modifying files.
5. Execute prompts in numeric order. Do not skip acceptance gates.
6. Commit after each accepted phase and tag releases.
7. Keep engineering calculations deterministic, unit-aware, versioned and independently tested.
8. Do not launch with unverified product specifications or untested electrical design rules.

## Important scope note
This is an execution specification and starter artefact pack, not a finished or certified solar engineering application. Engineering rules, jurisdictional standards, protection sizing, grid-code compliance and legal requirements must be reviewed by qualified professionals for each launch market. The included SQL is a starter schema, not a complete production migration.

## Initial MVP boundary
- Tenant/user administration and white-label basics.
- Product catalogue, manufacturer records, datasheets, supplier offers and approvals.
- Customer/site/project management.
- Grid-tied 2D layout for a defined initial roof geometry scope.
- Deterministic PV string and inverter compatibility checks for explicitly supported equipment.
- BOM, pricing snapshot and branded PDF proposal.
- Audit logs, backups, security tests and subscription foundation.

Hybrid/off-grid, advanced 3D, shading simulation, automated procurement, marketplace payments, satellite roof extraction and IoT monitoring are staged after MVP unless separately approved.
