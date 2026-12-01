# Working on the project from another PC

The code lives in a private GitHub repository. Secrets never do: `.env`, `.env.production`, Razorpay keys,
the Cloudflare tunnel token, the imagery key and database backups stay off Git (see `.gitignore`).

## 1. Install once
- **Git for Windows**: https://git-scm.com/download/win (includes Git Credential Manager for the GitHub sign-in).
- **Docker Desktop**: https://www.docker.com/products/docker-desktop/ (WSL 2 backend). Give it at least 4 GB RAM.
- Optional, for running tests or the frontend outside Docker: Python 3.13 and Node.js 22 LTS.
- Optional: VS Code and Claude Code.

## 2. Get the code
```powershell
cd D:\Projects
git clone https://github.com/<account>/<repo>.git Tanish_Solar_Design_Cloud
cd Tanish_Solar_Design_Cloud
git config user.name "Your Name"
git config user.email "you@example.com"
```
The first clone opens a browser to sign in to GitHub.

## 3. Run it
```powershell
docker compose up --build
```
- Web: http://localhost:3000, API docs: http://localhost:8000/api/docs
- Local dev needs no `.env`: `docker compose` supplies safe local defaults. To try Razorpay test mode or the
  satellite view locally, copy `.env.example` to `.env` and fill in your own **test** keys. Never commit it.
- The local database starts empty. Sign up a new user at http://localhost:3000.

## 4. Daily routine
```powershell
git pull                 # before you start
# ...work...
git add -A
git commit -m "what changed"
git push                 # before you switch PCs
```
Always push before moving to the other PC and pull when you arrive, so the two copies never drift.

## 5. Checks before pushing (same as CI)
See `CLAUDE.md` → Commands for lint, type checks and tests.

## Not on Git, by design
| Item | Where it lives instead |
|---|---|
| `.env.production` (DB password, app secret, Razorpay live keys, tunnel token) | Only on the hosting PC, plus a copy in a password manager |
| Database and file backups (`D:\TSDC-backups`) | Hosting PC, synced to cloud storage (see `SELF_HOSTING.md`) |
| Local dev data (Docker volumes) | Each PC's own Docker; throwaway |
