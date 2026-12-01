# ADR-0003 — Self-host on the owner's PC behind a Cloudflare Tunnel

- **Status:** Accepted (product owner, 2026-12-01)
- **Supersedes:** the hosting part of ADR-0001. Google Cloud support stays in the code, so moving there later
  is a configuration change, not a rewrite.
- **Related:** Open Decision #4 (payments: Razorpay, live at launch, owner's choice 2026-12-01).

## Context
The owner chose to run Phase 8 from their own Windows PC instead of Google Cloud, publishing it through a
Cloudflare Tunnel. That removes cloud spend. It also removes managed backups, managed storage, Cloud Scheduler
and high availability, so those must be replaced on the PC.

## Decision
One Docker Compose stack, `docker-compose.selfhost.yml` (project `tsdc-prod`), started with `.env.production`:

| Need | On Google Cloud (ADR-0001) | Self-hosted |
|---|---|---|
| Public HTTPS | Load balancer + Cloud Armor | Cloudflare Tunnel (`tunnel` container). No inbound ports open on the PC; TLS and DDoS protection at Cloudflare |
| Web and API | Cloud Run | `web` and `api` containers, `restart: unless-stopped`. Only `web` is published, on 127.0.0.1:8080 |
| Database | Cloud SQL | `db` container (PostgreSQL 16), named volume, not published |
| Files | Cloud Storage, V4 signed URLs | `STORAGE_BACKEND=local`: a named volume. The API issues HMAC-signed links that expire in minutes and bind the key, type and size (`/api/v1/blobs/<token>`) |
| Scheduled jobs | Cloud Scheduler + Cloud Run Jobs | `jobs` container: cleanup, billing sweep and Razorpay reconciliation once a day |
| Backups | Cloud SQL backups, bucket versioning | `backup` container: nightly `pg_dump` and file archive to `BACKUP_DIR`, kept 14 days. The owner copies that folder off the PC |
| Secrets | Secret Manager | `.env.production` on the PC only (git-ignored), random secrets made by `new-env.ps1` |
| Payments | Razorpay | Razorpay live. The webhook reaches the API through the tunnel and the web app's `/api` proxy |

## Consequences
- **Availability depends on the PC.** Power cuts, Windows updates, sleep and internet outages take the site down.
  Docker Desktop must start at sign-in, and Windows must sign in after a restart. Cloudflare shows visitors an error
  page while the PC is down.
- **Backups are only as safe as where they are copied.** A disk failure loses everything not copied elsewhere.
  A restore drill is part of the launch checklist.
- **Capacity is one machine.** Fine for a pilot; revisit (ADR-0001 path) when load or uptime needs grow.
- Self-hosting is still `APP_ENV=production`: secure cookies, docs off, the test payment provider refused,
  Razorpay live keys required.
