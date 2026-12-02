# Self-hosting runbook (Windows PC + Cloudflare Tunnel)

Decision: [ADR-0003](../docs/adr/ADR-0003-self-hosting-cloudflare-tunnel.md). Every command below runs in
PowerShell from the repository folder, for example `D:\Projects\Tanish_Solar_Design_Cloud`.

`P` below is short for:

```powershell
docker compose -f docker-compose.selfhost.yml --env-file .env.production
```

## 1. One-time setup

### 1a. Windows, so the site comes back by itself
1. **Docker Desktop** → Settings → General → tick *Start Docker Desktop when you sign in*.
2. **Sign-in after restart:** Docker Desktop only starts once someone signs in. Either sign in after every
   restart, or turn on automatic sign-in for this Windows account.
3. **Power:** Settings → System → Power → *Sleep: Never* when plugged in. Keep the PC on a UPS if possible.
4. **Windows Update:** Settings → Windows Update → Advanced → *Active hours* covering the working day, so
   restarts happen at night.

### 1b. Cloudflare (owner, in the Cloudflare dashboard)
1. Add your domain to Cloudflare and switch its nameservers to Cloudflare's, if it is not there yet.
2. Zero Trust → Networks → Tunnels → **Create a tunnel** → *Cloudflared* → name it `tsdc`.
3. On the install page, choose **Docker**. Copy only the long token after `--token`. Don't run the command:
   the stack's `tunnel` container runs cloudflared for you.
4. **Public hostname:** subdomain `app` (or your choice), your domain, service type **HTTP**, URL **`web:8080`**.
   Then add a second public hostname with the same subdomain, **Path** `^/api/`, URL **`api:8080`**, and
   drag it above the first ([PERFORMANCE.md](PERFORMANCE.md) section 2.1).
5. Recommended: SSL/TLS → Edge Certificates → *Always Use HTTPS* on.

### 1c. The settings file (owner)
```powershell
powershell -ExecutionPolicy Bypass -File operations\selfhost\new-env.ps1
notepad .env.production
```
`new-env.ps1` fills in random `APP_SECRET_KEY` and `POSTGRES_PASSWORD`. You type:
- `PUBLIC_APP_URL`: the full public address, for example `https://app.yourdomain.com`.
- `PLATFORM_OWNER_EMAIL`: the sole Tanish Solar Design administrator's login email.
- `TUNNEL_TOKEN`: from step 1b.3.
- `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`: Razorpay Dashboard, **Live mode** → Account & Settings → API Keys.
- `PAYMENT_WEBHOOK_SECRET`: a long random phrase you make up. Use the same phrase in step 1e.
- `SUPPORT_EMAIL`, `SUPPORT_PHONE`: shown to customers under **Help** in the app header.
- Capacity settings (`API_WORKERS`, `*_CPUS`, `*_MEMORY`): the defaults suit a 4-core, 16 GB PC. See
  [PERFORMANCE.md](PERFORMANCE.md) before changing them, and for the Cloudflare settings (route
  `/api/` to `api:8080`, caching, rate limiting), uptime monitoring and off-site backups.

`.env.production` is git-ignored. Never commit it, email it, or paste it into chat.

### 1d. First start
Stop the development stack first, so the PC doesn't run two copies:
```powershell
docker compose down          # development stack; its test data stays in its own volumes
P up -d --build
P ps                         # api, web, jobs, tunnel, backup and db should be "running"/"healthy"
```
Create the platform-owner login. Its login ID is `PLATFORM_OWNER_EMAIL`; you type the password twice
(at least 12 characters). It is never put on the command line:
```powershell
P exec api python -m app.billing.admin create-owner --name "Your Name"
```
Then sign in at `PUBLIC_APP_URL/admin` to open the Platform Control Center.

Forgot the password? `P exec api python -m app.billing.admin reset-owner-password` sets a new one and signs
out every browser using the old one. (If you already registered that email through the website, use
`grant-admin you@yourdomain.com` instead of `create-owner`.)

### 1e. Razorpay webhook (owner, Razorpay Dashboard, Live mode)
Account & Settings → Webhooks → **Add new webhook**:
- URL: `https://app.yourdomain.com/api/v1/billing/webhooks/razorpay`
- Secret: the same phrase as `PAYMENT_WEBHOOK_SECRET`
- Events: `subscription.charged`, `subscription.pending`, `subscription.halted`, `subscription.cancelled`,
  `subscription.completed`

Then, in the app's Platform console, check the plans and prices before any company pays.

### 1f. Supplier marketplace payments (owner; see ADR-0004)
Do these before the first marketplace order. Get a CA to confirm the GST TCS, 194-O TDS and invoicing first.
1. Ask Razorpay to activate **Route** on your account (Dashboard → Route).
2. Add a **second webhook** (Account & Settings → Webhooks → Add new webhook):
   - URL: `https://app.yourdomain.com/api/v1/market/webhooks/razorpay`
   - Secret: the same phrase as `PAYMENT_WEBHOOK_SECRET`
   - Events: `payment_link.paid`, `payment_link.expired`, `payment_link.cancelled`
3. For each supplier you approve:
   - Create a linked account under Route → Linked accounts, with the supplier's KYC and bank details.
   - Paste its `acc_...` id in Platform console → Suppliers → Payout account. A supplier without one is not paid:
     the payout waits and is retried by the daily job.
4. Check the margin and withholding rates in Platform console → Marketplace.

## 2. Everyday operations

| Task | Command |
|---|---|
| Status | `P ps` |
| Logs (last hour) | `P logs --since 1h api web tunnel` |
| Restart everything | `P restart` |
| Stop the site | `P stop` |
| Update to new code | `git am <patch>` (or `git pull`), then `P up -d --build`. Migrations run first, automatically |
| Backup now | `P exec backup sh /backup.sh once` |

## 3. Backups
- Every night after 02:30 IST the `backup` container writes `db-<time>.dump` and `files-<time>.tar.gz` to
  `BACKUP_DIR` (default `D:\TSDC-backups`) and deletes copies older than `BACKUP_KEEP_DAYS` (14).
- **Copy that folder off this PC** at least weekly: an external drive, or a synced cloud folder (Google Drive or
  OneDrive desktop app pointed at `D:\TSDC-backups`). A backup that only lives on this PC dies with its disk.
- Check: `P logs backup` shows `backup ... done` every day.

## 4. Restore (drill this once before launch)
```powershell
P stop api web jobs tunnel
# database: replace everything with the chosen dump
P exec -T db dropdb -U tsdc tsdc
P exec -T db createdb -U tsdc tsdc
Get-Content -AsByteStream D:\TSDC-backups\db-YYYYMMDD-HHMM.dump | P exec -T db pg_restore -U tsdc -d tsdc --no-owner
# files: unpack the matching archive into the files volume
docker run --rm -v tsdc-prod_files:/data/files -v D:\TSDC-backups:/b busybox sh -c "rm -rf /data/files/* && tar -xzf /b/files-YYYYMMDD-HHMM.tar.gz -C /data/files && chown -R 10001:10001 /data/files"
P up -d
```
Restore the db and files archives from the **same night**.

## 5. When the site is down
1. Is the PC on and signed in, and is Docker Desktop running?
2. `P ps`: anything not running → `P up -d`.
3. `tunnel` running but the site still unreachable → `P logs tunnel`. An "Unauthorized" error means the token
   is wrong or the tunnel was deleted in Cloudflare.
4. The site works locally at http://127.0.0.1:8080 but not publicly → check the public hostname in Cloudflare
   points to `web:8080`.

## 6. What this setup does not give you
No automatic failover, no off-site backups unless you copy them, and one PC's capacity. See ADR-0003 for when to
move to the Google Cloud setup in [GCP_SETUP.md](GCP_SETUP.md).
