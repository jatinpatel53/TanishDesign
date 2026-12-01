# Environment and Deployment Runbook (Google Cloud)

**Current hosting: self-hosted on the owner's PC behind a Cloudflare Tunnel** — see
`docs/adr/ADR-0003-self-hosting-cloudflare-tunnel.md` and the runbook `operations/SELF_HOSTING.md`.
The Google Cloud setup below (ADR-0001, `operations/GCP_SETUP.md`) is the later upgrade path.

## Environments
| Env | Where | Database | Files |
|---|---|---|---|
| local | Docker Compose on a developer machine | `postgres:16` container | `fake-gcs-server` container |
| dev | GCP project `tsdc-dev`, asia-south1 | Cloud SQL PG16, smallest shared-core tier, no HA | `tsdc-dev-files` bucket |
| staging | GCP project `tsdc-staging`, asia-south1 | Cloud SQL PG16, production-like tier, no HA | `tsdc-staging-files` |
| production | GCP project `tsdc-prod`, asia-south1 | Cloud SQL PG16, HA once RPO/RTO is decided | `tsdc-prod-files` |

Project IDs are placeholders until the product owner creates them (globally unique IDs may need a suffix).

## Environment variables
API (`backend/app/core/config.py` validates these at start-up; the app refuses to start on a bad config):

| Variable | Local value | Hosted source |
|---|---|---|
| `APP_ENV` | `local` | `dev` / `staging` / `production` |
| `APP_SECRET_KEY` | any 32+ char string | Secret Manager `tsdc-app-secret-key` |
| `DATABASE_URL` | `postgresql+psycopg://tsdc:tsdc@db:5432/tsdc` | Secret Manager `tsdc-database-url`, using the socket form `postgresql+psycopg://USER:PASS@/tsdc?host=/cloudsql/PROJECT:asia-south1:tsdc-pg` |
| `DB_POOL_SIZE` | `5` | `5` (keep `max-instances × pool` below the Cloud SQL connection limit) |
| `GCP_PROJECT_ID` | `local-dev` | project ID |
| `GCS_BUCKET_FILES` | `tsdc-local-files` | `tsdc-<env>-files` |
| `GCS_EMULATOR_HOST` | `http://gcs:4443` | unset |
| `STORAGE_BACKEND` | `gcs` (the emulator) | `gcs` on Google Cloud; `local` when self-hosting |
| `LOCAL_STORAGE_DIR` | unused | self-hosting: `/data/files` (a Docker volume) |
| `TASKS_BACKEND` | `inline` | `cloud_tasks` |
| `TASKS_QUEUE` | unset | `tsdc-default` |
| `CORS_ORIGINS` | `http://localhost:3000` | the `tsdc-web` URL |
| `PUBLIC_APP_URL` | `http://localhost:3000` | the `tsdc-web` URL / custom domain |
| `LOG_LEVEL` | `INFO` | `INFO` |
| `PAYMENT_PROVIDER` | `test` (or `razorpay` with test keys) | `razorpay` |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `PAYMENT_WEBHOOK_SECRET` | unset, or the owner's `rzp_test_` keys in `.env` | Secret Manager (`rzp_live_` keys only in production) |
| `EMAIL_PROVIDER_*` | later phases | Secret Manager |

Web (`frontend/`): `API_BASE_URL` (server-side calls), `NEXT_PUBLIC_API_BASE_URL` (browser calls).

Cloud Run sets `PORT` itself; both containers listen on `$PORT` (default 8080).

Secrets are injected by Secret Manager in hosted environments. `.env` is local-only and never committed;
`.env.example` holds placeholders only.

## Cloud deployment shape
- `tsdc-api`: Cloud Run service, `--region asia-south1`, `--service-account tsdc-api@…`,
  `--add-cloudsql-instances PROJECT:asia-south1:tsdc-pg`, `--set-secrets` for the secrets above,
  `--timeout 300`, `--concurrency 40`, `--min-instances 0` (dev/staging), `--max-instances 5` to start.
- `tsdc-web`: Cloud Run service, no database access.
- `tsdc-migrate`: Cloud Run Job using the API image with command `alembic upgrade head`. Run before shifting traffic.
- Later: `tsdc-engine-batch` and `tsdc-export` Cloud Run Jobs; Cloud Tasks queue `tsdc-default`.
- TLS is terminated by Cloud Run (default `*.run.app` URLs). Custom domain + external HTTPS load balancer +
  Cloud Armor are added at Phase 8.
- Database access is restricted to the `tsdc-api` and `tsdc-jobs` service accounts (`roles/cloudsql.client`).
- Images are tagged with the git SHA and deployed by digest.

## Deployment checklist
- [ ] Database migration reviewed and tested against a copy of the target data.
- [ ] Cloud SQL on-demand backup taken before a risky migration.
- [ ] Image digest and release tag recorded.
- [ ] Secret Manager versions and environment config checked.
- [ ] `tsdc-migrate` job succeeded.
- [ ] New Cloud Run revision deployed with `--no-traffic`, `/readyz` green on its tagged URL.
- [ ] Traffic shifted; smoke tests pass.
- [ ] Error rate/latency watched in Cloud Monitoring for 30 minutes.
- [ ] Rollback path: `gcloud run services update-traffic tsdc-api --to-revisions PREVIOUS=100`.
