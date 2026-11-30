# CLAUDE.md — working rules for this repository

Tanish Solar Design Cloud: multi-tenant solar design SaaS. Modular monolith. Hosted on Google Cloud `asia-south1`.

## Read first
`README.md`, `docs/ARCHITECTURE.md`, `docs/adr/ADR-0001-google-cloud-hosting.md`, `docs/ENGINEERING_RULES.md`,
`roadmap/GCP_BUILD_PLAN.md` (current step), `prompts/00_MASTER_PROJECT_DIRECTIVE.md`.

## Layout
- `backend/` FastAPI API (Python 3.13, SQLAlchemy 2, Alembic, psycopg 3). `app/core` config + logging,
  `app/db` engine/session, `app/api` routers, `app/tasks` background-work adapter, `migrations/` Alembic.
- `frontend/` Next.js (App Router, TypeScript, Tailwind v4, standalone output).
- `database/INITIAL_SCHEMA.sql` baseline DDL, applied by migration `0001`. New schema changes go in new Alembic
  revisions — never edit 0001 or the baseline SQL after it has been applied anywhere shared.
- `docs/`, `roadmap/`, `prompts/`, `operations/` specifications and runbooks.

## Commands
```bash
docker compose up --build                       # full local stack (web :3000, api :8000, db :5432, gcs :4443)
cd backend && pip install -r requirements.txt -e ".[dev]"
cd backend && ruff check . && ruff format --check . && mypy app engine
cd backend && TEST_DATABASE_URL=postgresql+psycopg://tsdc:tsdc@localhost:5432/tsdc_test pytest -q
cd backend && DATABASE_URL=... alembic upgrade head
cd frontend && npm ci && npm run lint && npm run typecheck && npm run build
```
`TEST_DATABASE_URL` is dropped and recreated by the tests: never point it at a database you care about.

## Rules
- Tenant context comes from the authenticated membership, never from request bodies. Every tenant-owned query
  takes the organization from the request context. Add a cross-tenant test for every new endpoint.
- Roles are the fixed list in the schema (`memberships.role` CHECK). Do not add role tables without an ADR.
- Unknown values stay NULL. Never default safety-critical engineering inputs.
- Engineering code must not import FastAPI, SQLAlchemy, or Google Cloud libraries.
- Google Cloud access only through adapters (`TaskDispatcher`, `BlobStore`); local dev uses inline tasks and the
  `fake-gcs-server` emulator.
- Cloud Run is stateless: no writes outside `/tmp`; listen on `$PORT`; long work goes to a Cloud Run Job.
- Secrets come from Secret Manager in hosted envs; never commit `.env` or service-account keys.
- **Do not create, change, or spend on real GCP resources without the product owner's explicit approval.**
- Stop at each phase gate and produce the handoff in `prompts/10_PHASE_HANDOFF_TEMPLATE.md`.
