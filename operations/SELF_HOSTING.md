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
5. Recommended: SSL/TLS → Edge Certificates → *Always Use HTTPS* on.

### 1c. The settings file (owner)
```powershell
powershell -ExecutionPolicy Bypass -File operations\selfhost\new-env.ps1
notepad .env.production
```
`new-env.ps1` fills in random `APP_SECRET_KEY` and `POSTGRES_PASSWORD`. You type:
- `PUBLIC_APP_URL`: the full public address, for example `https://app.yourdomain.com`.
- `TUNNEL_TOKEN`: from step 1b.3.
- `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`: Razorpay Dashboard, **Live mode** → Account & Settings → API Keys.
- `PAYMENT_WEBHOOK_SECRET`: a long random phrase you make up. Use the same phrase in step 1e.

`.env.production` is git-ignored. Never commit it, email it, or paste it into chat.

### 1d. First start
Stop the development stack first, so the PC doesn't run two copies:
```powershell
docker compose down          # development stack; its test data stays in its own volumes
P up -d --build
P ps                         # api, web, jobs, tunnel, backup and db should be "running"/"healthy"
```
Open `PUBLIC_APP_URL` in a browser, register your company, then make yourself the platform owner:
```powershell
P exec api python -m app.billing.admin grant-admin you@yourdomain.com
```

### 1e. Razorpay webhook (owner, Razorpay Dashboard, Live mode)
Account & Settings → Webhooks → **Add new webhook**:
- URL: `https://app.yourdomain.com/api/v1/billing/webhooks/razorpay`
- Secret: the same phrase as `PAYMENT_WEBHOOK_SECRET`
- Events: `subscription.charged`, `subscription.pending`, `subscription.halted`, `subscription.cancelled`,
  `subscription.completed`

Then, in the app's Platform console, check the plans and prices before any company pays.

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
