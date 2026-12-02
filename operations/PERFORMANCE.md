# Performance, capacity and support readiness (self-hosting)

How the self-hosted stack ([SELF_HOSTING.md](SELF_HOSTING.md), ADR-0003) is tuned to keep the PC's
load low while serving as many customers at once as possible, and what keeps customers looked after
when something goes wrong. `P` means
`docker compose -f docker-compose.selfhost.yml --env-file .env.production`.

## 1. What is already set in the project

| Setting | Where | Why |
|---|---|---|
| 3 API processes (`API_WORKERS`) | `docker-compose.selfhost.yml` → `WEB_CONCURRENCY` | One process used one CPU core; a PDF or Excel export held up everyone. Now exports run side by side |
| 10 + 5 database connections per process (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`) | same | The 8th simultaneous request no longer waits for a connection. 3 × 15 + jobs stays under PostgreSQL's 100 |
| PostgreSQL tuned (`PG_SHARED_BUFFERS` 512 MB, cache 1.5 GB, SSD costs) | `db` service `command` | Defaults assume 128 MB of memory |
| CPU and memory caps per container (`*_CPUS`, `*_MEMORY`) | each service | One heavy report cannot starve the database or freeze Windows |
| Log rotation: 3 × 10 MB per container | `x-logging` | Docker never deletes logs by itself; the disk would fill |
| One API call per page for the menu | `/auth/me` now carries `platform_admin` and `tsd_stock` | Was three calls (and three session lookups) on every page |
| Old sessions and sign-in attempts pruned after 30 days | `jobs` container, `app/jobs/cleanup.py` | Those tables grew forever |
| Time index on the audit log | migration 0021 | Keeps the platform Activity tab fast as the log grows |
| Real visitor IP from Cloudflare (`TRUST_CF_CONNECTING_IP`) | `api` env | Needed once `/api` bypasses the web app (step 2.1); keeps sign-in rate limits per visitor |
| `/status` uptime check | web app | Checks web → API → database in one request (section 4) |
| Help menu with email, phone and WhatsApp (`SUPPORT_EMAIL`, `SUPPORT_PHONE`) | app header | Customers can reach you from every page |
| Optional off-site backup copy (`offsite` profile) | compose | Section 5 |

**Size for your PC.** The defaults suit 4+ CPU cores and 16 GB RAM. No `*_CPUS` value may exceed the
cores Docker can use, or the container will not start. On a 2-core machine set `API_WORKERS=2`,
`API_CPUS=2`, `DB_CPUS=1`, `WEB_CPUS=1`. After changing any of these: `P up -d`.

## 2. Cloudflare dashboard (owner, about 20 minutes)

### 2.1 Send `/api` straight to the API (biggest single saving)
Zero Trust → Networks → Tunnels → `tsdc` → **Public Hostname** → **Add a public hostname**:
- Subdomain and domain: the same as the existing one (for example `app.yourdomain.com`)
- **Path:** `^/api/`
- Service: **HTTP**, URL **`api:8080`**

Then make sure this new entry is **above** the catch-all entry that points to `web:8080` (drag it up;
Cloudflare uses the first match). Now API calls and file uploads skip the Next.js server instead of
passing through it, which halves the work per request and stops uploads being held in Node's memory.
The web app keeps its `/api` proxy, so nothing breaks if the rule is missing.

Check: open the site, sign in, open a project. Then `P logs --since 5m web` should show no
`/api/v1/...` traffic from browsers.

### 2.2 Let Cloudflare serve the app's files
Caching → Cache Rules → **Create rule**: *URI Path starts with* `/_next/static/` → **Eligible for cache**,
Edge TTL **Use cache-control header** (Next.js marks these files immutable). Scripts, styles and fonts
then come from Cloudflare's servers in India instead of your PC. Do **not** cache `/app`, `/api` or `/`:
those pages are personal to each signed-in user.

Speed → Optimization → turn on **HTTP/3** (and **Brotli** if your dashboard still shows the switch;
newer accounts compress automatically).

### 2.3 Block sign-in floods before they reach the PC
Security → WAF → **Rate limiting rules** → Create (the free plan includes one rule):
- If incoming requests match: *URI Path* `equals` `/api/v1/auth/login` **or** `/api/v1/auth/register`
- Same IP, more than **10 requests per 10 seconds** (or what your plan offers) → **Block**

The app has its own per-email and per-IP limits; this rule stops the traffic at Cloudflare, so the PC
never does the work.

## 3. Docker Desktop memory on Windows
Docker Desktop runs inside WSL2, which by default may take half of Windows' memory and keep it.
Create `C:\Users\<you>\.wslconfig`:
```ini
[wsl2]
memory=8GB        # at least the sum of the *_MEMORY limits plus ~1 GB; leave the rest for Windows
processors=4      # at least the largest *_CPUS value
swap=2GB
```
Then in PowerShell: `wsl --shutdown`, and start Docker Desktop again.

## 4. Know before your customers do: uptime monitoring
Use any free external monitor (for example UptimeRobot or Better Stack):
- URL `https://app.yourdomain.com/status`, every 5 minutes, alert by email/SMS/WhatsApp on failure.
- It returns 200 only when the tunnel, web app, API and database all work; 503 or no answer means
  customers are affected.

When the PC is down, Cloudflare shows visitors its own error page. If your Cloudflare plan offers
**Custom Pages** for 5xx / tunnel errors, add one with your support phone and email. Otherwise put
those details on your public website so customers know where to turn.

## 5. Off-site backups (automatic)
Nightly backups land in `BACKUP_DIR` on this PC. To copy them to Google Drive (or OneDrive, S3, ...)
every 6 hours:
1. Make an rclone remote once, saved into the project's git-ignored folder:
   ```powershell
   docker run --rm -it -v ${PWD}\operations\selfhost\rclone:/config/rclone rclone/rclone:1.68 config
   ```
   Choose *n* (new remote), name it `gdrive`, type `drive`, and follow the sign-in steps.
2. In `.env.production`: `OFFSITE_REMOTE=gdrive:TSDC-backups`
3. `P --profile offsite up -d`, then `P logs offsite` should show `offsite copy done`.

The copy never deletes anything in the cloud folder; clear old copies there yourself now and then.
Still run the restore drill in SELF_HOSTING.md once before launch.

## 6. Before launch: measure
Run a short load test from another machine against a copy of the site (not with real customers on it),
for example with k6 or Locust: sign in, list projects, open a design, generate a BOM PDF, with 20, 50
and 100 simulated users. Watch `docker stats` on the PC. If the API sits at its CPU cap, raise
`API_WORKERS`/`API_CPUS` (if the PC has cores to spare); if the database does, raise `DB_CPUS` and
`PG_SHARED_BUFFERS`.

## 7. When to move off the PC
Speed is rarely the first limit; **uptime** is. Power cuts, Windows updates and internet outages take
every customer offline. As soon as a customer depends on the platform daily, run the same compose file
on a small Linux VPS in India (2 vCPU / 4 GB to start, 4 vCPU / 8 GB as you grow). Install Docker,
copy the project and `.env.production`, restore the latest backup (SELF_HOSTING.md section 4), and
start it with the same tunnel token. Cloudflare then sends traffic to the VPS; no DNS or code changes.
Linux also removes Docker Desktop's WSL2 overhead.

## 8. Deliberately not done yet: a background queue for documents
PDF/Excel documents and catalogue imports are still produced inside the request. With several API
processes that is fine at pilot scale. If the load test (section 6) shows document requests taking
more than a few seconds, or `docker stats` shows the API at its cap while documents are generated,
move that work to the `jobs` container with a PostgreSQL-backed queue (`FOR UPDATE SKIP LOCKED`)
behind the existing `TaskDispatcher` adapter, and show customers "Generating…" until the file is
ready. That is a schema and UI change, so it waits until measurements say it is needed.
