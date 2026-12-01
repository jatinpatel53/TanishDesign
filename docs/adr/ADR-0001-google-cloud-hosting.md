# ADR-0001 — Host on Google Cloud, Mumbai (asia-south1)

- **Status:** Accepted (product owner, 2026-11-27). Hosting part superseded by ADR-0003 (self-hosting) on 2026-12-01; the code keeps Google Cloud support.
- **Resolves:** Open Decisions Register #4 (cloud provider); partly #5 (data residency: primary region India)

## Context
The platform needs managed PostgreSQL, private object storage, container hosting, a secret manager and
centralised logging. The first launch market is India, so latency and data residency favour an Indian region.
The team is small, so the platform must be low-ops and start cheap.

## Decision
Use Google Cloud, region `asia-south1` (Mumbai), for every environment.

| Need | Service | Notes |
|---|---|---|
| Web app (Next.js) | Cloud Run service `tsdc-web` | Container, scales to zero in dev/staging |
| API (FastAPI) | Cloud Run service `tsdc-api` | Same image also runs migrations as a Cloud Run Job |
| Heavy / long work (engineering runs, imports, PDF/XLSX export) | Cloud Run Jobs + Cloud Tasks | Replaces Redis + Celery. Short async tasks go through Cloud Tasks to an internal API endpoint; long batch work runs as a Cloud Run Job |
| Database | Cloud SQL for PostgreSQL 16 | `pgcrypto`, `citext` extensions; private IP; automated backups + PITR |
| Files (datasheets, logos, exported proposals/BOMs) | Cloud Storage, private buckets | Uniform bucket-level access, versioning, V4 signed URLs for upload/download |
| Secrets | Secret Manager | Mounted into Cloud Run as env vars; `.env` is local-only |
| Images | Artifact Registry (`asia-south1-docker.pkg.dev`) | Image digest recorded per release |
| Logs / errors / uptime | Cloud Logging, Error Reporting, Cloud Monitoring uptime checks | App writes structured JSON logs to stdout |
| Builds / deploys | GitHub Actions (CI) + Cloud Build or GitHub Actions with Workload Identity Federation (CD) | No long-lived service-account keys |

### Explicitly deferred
- **High availability:** Cloud SQL starts as a single-zone instance. Turn on regional HA before production launch
  or when the RPO/RTO decision (Open Decision #9) requires it.
- **Redis / Memorystore:** not used at first. Rate limits use PostgreSQL counters (and Cloud Armor later);
  caching is added only after measurement.
- **Load balancer, Cloud Armor (WAF), custom domains:** added at staging/pilot hardening (Phase 8). Until then
  Cloud Run default URLs are used for dev/staging.
- **Disaster-recovery region:** cross-region backup copies to `asia-south2` (Delhi) can be added later.

## Consequences
- Background work is designed around an adapter (`TaskDispatcher`) with an inline local implementation and a
  Cloud Tasks implementation, so domain code never imports Google SDKs directly.
- Object storage is accessed through a `BlobStore` adapter: local dev uses the `fake-gcs-server` emulator,
  hosted environments use real GCS. Engineering code stays free of any cloud dependency.
- Cloud Run requests have a timeout (max 60 min, we set 300 s on the API); anything longer must be a Job.
- Cloud Run instances are stateless: no local file writes beyond `/tmp` scratch.
- Database connections from Cloud Run use the Cloud SQL Auth Proxy unix socket (`/cloudsql/<connection-name>`)
  with IAM-restricted service accounts; connection pool size is kept small per instance.
- **No GCP resource is created or billed without the product owner's explicit approval.** The setup commands in
  `operations/GCP_SETUP.md` are a runbook, not something CI runs.
