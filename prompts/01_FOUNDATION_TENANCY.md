# Claude Code Prompt 01 — Foundation, PostgreSQL and Tenancy

Implement Phase 1 only. First inspect repository and preserve existing working code.

Build:
- Docker Compose local development for frontend, API, PostgreSQL 16 and the `fake-gcs-server` Cloud Storage emulator.
- Cloud Run-ready Dockerfiles for API and web (listen on `$PORT`, non-root, `linux/amd64`).
- Alembic migration that applies `database/INITIAL_SCHEMA.sql`; the same image runs migrations as a Cloud Run Job.
- FastAPI application structure with configuration validation.
- SQLAlchemy 2.x models and Alembic migrations.
- Organization, user, membership and role model.
- Authentication and organization membership context.
- Server-side authorization dependency; never trust organization ID supplied by browser.
- Audit event service.
- Health/readiness endpoints (`/healthz`, `/readyz`) and structured JSON logging compatible with Cloud Logging.
- `TaskDispatcher` interface with an inline implementation (Cloud Tasks implementation can be a stub).
- CI for lint, typing, tests and frontend build.
- Seed script for local development only.

Requirements:
- Migrate a fresh database from empty to head.
- Add tests proving a user cannot access another tenant's data, including manipulated UUIDs.
- Use secure password hashing and secure session/token practices.
- Do not store secrets in source control.
- Add docs for local startup and migration commands.
- Staging deploy to Cloud Run only after the product owner approves creating GCP resources (see operations/GCP_SETUP.md).

Run all tests and show exact commands/results. Stop when Gate A in roadmap/MILESTONES_AND_ACCEPTANCE.md passes. Do not start catalogue or design modules.
