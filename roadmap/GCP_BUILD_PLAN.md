# Build plan on Google Cloud (step by step)

This plan maps `roadmap/EXECUTION_ROADMAP.md` onto the Google Cloud setup in ADR-0001. Each phase ends with a
check-in: the product owner reviews the handoff (`prompts/10_PHASE_HANDOFF_TEMPLATE.md`) and says go before the
next phase starts. **No GCP resource is created or billed without explicit approval** — those steps are marked 💳.

## Phase 1 — Foundation and tenancy (Gate A)
| Step | Scope | Status |
|---|---|---|
| 1.1 | Repo scaffold: FastAPI API, Next.js web, Alembic baseline applying `INITIAL_SCHEMA.sql`, `/healthz` + `/readyz`, Cloud Logging JSON logs, error envelope, config validation, `TaskDispatcher` (inline), Docker Compose (PostgreSQL 16 + GCS emulator), Cloud Run Dockerfiles, CI | **Done** |
| 1.2 | SQLAlchemy models for identity/tenancy tables; Argon2id password hashing; register / login / logout with server-side sessions (`sessions` table, HttpOnly Secure cookie, CSRF token); rate-limited login | **Done** |
| 1.3 | Organization context: membership lookup, active-organization switch, `require_role(...)` dependency over the fixed role list; invitations (hashed tokens, expiry) | **Done** |
| 1.4 | Audit event service (append-only) wired into auth, membership and role changes; request ID on every event; activity log page | **Done** |
| 1.5 | Tenant A/B isolation test matrix (manipulated UUIDs, cross-org IDs in body/path); web: login, register, invite-accept, org switcher; smoke test script | **Done** |
| 1.6 💳 | GCP dev project: run `operations/GCP_SETUP.md` (Cloud SQL PG16 single zone, bucket, secrets, Artifact Registry, service accounts); deploy `tsdc-migrate`, `tsdc-api`, `tsdc-web` to Cloud Run; GitHub Actions deploy via Workload Identity Federation | Needs approval |
| ✅ | **Check-in: Gate A** | |

## Phase 2 — Catalogue / PIM (Gate B)
| Step | Scope | Status |
|---|---|---|
| 2.1 | `BlobStore` adapter (GCS + emulator), `stored_files` table, upload request → direct upload → verify (size, type, file signature, checksum recorded) → signed download; audit events; smoke test | **Done** |
| 2.2 | Catalogue core API: manufacturers, seeded categories, products (tenant-private; global records read-only), typed specification versions with draft → in review → approved → retired, separation of duties, source reference, datasheet link, audit | **Done** |
| 2.3 | Catalogue UI: list and filter, product detail, edit draft, version history, approval queue, datasheet upload | **Done** |
| 2.4 | Suppliers and regional offers (currency, region, validity, MOQ, lead time); prices never touch technical specs; TSD inventory kept separate | **Done** |
| 2.5 | CSV/XLSX import: staging, preview, row-level validation, duplicate detection, atomic publish; CSV export with formula-injection protection; stale upload cleanup (`tsdc-cleanup` Cloud Run Job). Imports run inside the request (20 MB / 5,000 rows); moving very large files to a Cloud Run Job waits for the Cloud Tasks dispatcher (Phase 5) | **Done** |
| ✅ | **Check-in: Gate B** | Deferred: the owner reviews everything at the end |

## Phase 3 — Customers, sites, projects
| Step | Scope | Status |
|---|---|---|
| 3.0 | Professional redesign: design tokens and shared components (buttons, cards, tables, alerts), sidebar app shell with mobile drawer, landing page, dashboard with live counts (`GET /organization/summary`) and a role-aware setup checklist, split-screen sign-in pages, friendly 404 and error pages | **Done** |
| 3.1 | Customers and contacts: migration 0007 (customer type, GSTIN, billing address, notes, archive; `customer_contacts` with one main contact), API with search, paging, duplicate warning (email or GSTIN), CSV export, audit without personal data; list, add, detail and contacts screens; dashboard count | **Done** |
| 3.2 | Sites: migration 0008 (roof type, usable area, height, LT/HT, phase, consumer number, tariff, monthly use, notes, archive; latitude and longitude together or not at all), API with search across sites and customers, exact decimals as strings; add/edit site with "use my location" and paste-from-map, site page with a clearly labelled rough size guide, Sites list | **Done** |
| 3.3 | Projects: migration 0009 (per-organization PRJ numbers, site must belong to the project's customer, revision lock_version, one open and one released revision per project), four-step start-a-project wizard with sizing suggestions, project workspace with autosave and conflict detection, draft → engineering review → release workflow (released revisions immutable, also by trigger), first generation/savings/payback estimate in exact decimals, projects on dashboard, customer and site pages | **Done** |
| ✅ | **Check-in** (owner reviews at the end) | |

## Phase 4 — 2D design studio (Gate C)
| Step | Scope | Status |
|---|---|---|
| 4.1 | Geometry library (Python authority plus TypeScript twin, one shared test file), design document in each revision (ADR-0002), save/load API with locking, rule checks returned as issues, layout issues block review, capacity from the layout | **Done** |
| 4.2 | Design studio screen (SVG editor: draw roofs and obstacles, auto-fill, select and delete, zoom, pan, snapping, dimensions, undo/redo, autosave); live checks with the same rules as the server; read-only for locked revisions | **Done** |
| 4.3 | Module from the catalogue (size and power read by the server from the approved datasheet), live count and kWp, layout drawing export (SVG and PNG with title block) | **Done** |
| ✅ | **Check-in: Gate C** (owner reviews at the end) | |

## Phase 5 — Engineering engine (Gate D)
Standalone `engine/` Python package (no FastAPI/DB/GCP imports); single runs synchronous in the API, batch runs as
the `tsdc-engine-batch` Cloud Run Job. Golden vectors need a qualified reviewer.

| Step | Scope | Status |
|---|---|---|
| 5.1 | `backend/engine`: typed Decimal inputs and outputs, ruleset register (TSDC-GT-STRING 1.0.0-draft), string checks (data completeness, cold Voc, MPPT window, parallel strings, MPPT currents), trace per finding, `unsupported` for unknown methods; golden vectors G1–G6, boundary, missing-data and property tests | **Done** |
| 5.2 | Migration 0010 extends append-only `calculation_runs`; run, list and read API with audit; module from the approved datasheet in the layout, inverter from the approved catalogue | **Done** |
| 5.3 | String check screen: inverter picker, MPPT rows, site temperatures with no defaults, results with working shown, run history | **Done** |
| 5.4 | Batch re-run (`python -m app.engineering.batch`, also the inline task `engineering.rerun_string_checks`), ruleset register and API docs | **Done** |
| ⏸ | Cloud Run Job `tsdc-engine-batch` and the Cloud Tasks dispatcher are created with hosting (💳, needs approval) | Later |
| ✅ | **Check-in: Gate D** (owner reviews at the end; golden vectors need a qualified engineer) | |

## Phase 6 — BOM and documents (Gate E)
BOM + price snapshots; PDF/XLSX generated in the `tsdc-export` Cloud Run Job, stored in GCS, served by signed URL.

| Step | Scope | Status |
|---|---|---|
| 6.1 | Migration 0011: BOM numbers per revision, one draft per revision, lines with exact approved datasheet version, quantity, unit, provenance and price choice (supplier offer or typed price), tax rate and exchange rate with source; build from the roof layout and the newest string check | **Done** |
| 6.2 | Pricing: cheapest current offer in the BOM's currency and region picked to start, alternatives with dates listed, typed prices with a reference; tax and exchange rates never assumed; release checks (approved datasheets, layout and string check match, prices current, rates present) then freezes price snapshots; database guards keep released BOMs and snapshots immutable; new version supersedes on release | **Done** |
| 6.3 | Migration 0012: append-only `documents`; proposal PDF, BOM PDF and BOM Excel rendered from frozen data only, stored in private GCS (never overwritten), downloaded by signed URL; organization branding (name, logo, colours, contacts) copied into each document | **Done** |
| 6.4 | Bill of materials screen (build, quantities, prices and alternatives, tax, totals, release checks, history, documents) and Branding screen with preview | **Done** |
| ⏸ | Files are rendered inside the request (they are small). The `tsdc-export` Cloud Run Job and Cloud Tasks are created with hosting (💳, needs approval); `render_document()` is already shared for that | Later |
| ⏸ | TSD inventory as a price source waits for the inventory module | Later |
| ✅ | **Check-in: Gate E** | **Accepted 30 Nov 2026** |

## Phase 7 — Billing and entitlements
Payment adapter, webhook verification and idempotency. **Check-in.**

| Step | Scope | Status |
|---|---|---|
| 7.1 | Migration 0013: plans (frozen once active, one default), subscriptions (one current, one open checkout), payment events, payments, with database guards; limits on members (with pending invitations), active projects and documents per month checked on the server (402 `plan_limit_reached`) | **Done** |
| 7.2 | Provider-neutral payment adapter with a built-in test provider (refused in production); signed webhooks with timestamp tolerance; events stored before processing, duplicates and reused ids rejected; checkout, renewal, failed payment (7-day grace), cancellation at period end; sweep; reconciliation against the provider's records; platform admin API and command-line admin grant | **Done** |
| 7.3 | Plan & billing screen (plan, usage, plans, test checkout, cancel, payments) and platform console (plans, companies and plan grants, payment messages, reconciliation) | **Done** |
| 7.4 | Migration 0014: warehouses, stock items, append-only stock ledger with balances kept by a database trigger (never below zero, row-locked), transfers, reversals, idempotency keys; Inventory screens | **Done** |
| 7.6 | Razorpay adapter (owner's choice): Subscriptions API checkout, signed webhooks, cancellation at Razorpay, reconciliation; migration 0016 `provider_plans`. Keys are entered by the owner | **Done** |
| ⏸ | Live Razorpay webhooks need the app hosted (or a tunnel); the sweep runs from the command line until Cloud Scheduler is set up with hosting (💳, needs approval) | Later |
| 7.5 | Migration 0015: purchase requests with approval (four eyes for admins), supplier quote requests and recorded prices with a line-by-line comparison, purchase orders (from a quote or direct), receiving into stock through the ledger with received quantities kept by database triggers; Purchasing screens | **Done** |
| 7.7 | Migration 0017: TSD stock shared only with companies the platform owner allows (grant and revoke, with history); TSD chooses shared items and partner prices; TSD stock as a BOM price source | **Done** |
| ⏸ | Stock reservations | Later |
| ⏳ | **Check-in: Phase 7** | Waiting for owner review |

## Phase 9 — Accounting and GST engine
Approved by the owner on 3 Dec 2026 (`docs/ACCOUNTING.md`). The plan sets the tier (none, basic or advanced).
One double-entry ledger underneath. **Check-in after 9.6.**

| Step | Scope | Status |
|---|---|---|
| 9.1 | Migration 0024: `plans.accounting_tier`; accounting settings (GSTIN, state, PAN, books start, lock date); chart of accounts with system accounts; append-only journal that must balance at commit (deferred triggers); numbering per financial year; tier check (402 `plan_upgrade_required`); manual journals, reversal, trial balance, account ledger; Accounting screen; tier selector in the platform console | **Done** |
| 9.2 | Basic: GST tax invoices from proposals/BOMs (CGST/SGST or IGST by place of supply, HSN), milestone invoices, receipts, expenses, supplier bills from purchase orders, customer/supplier balances and ageing, cash book, project profit, CSV export | **Done** |
| 9.3 | Advanced books: chart of accounts editor, debit/credit notes, P&L, balance sheet, cash flow, day book, year-end close | **Done** |
| 9.4 | GST return engine: GSTR-1, 1A, 3B, 2B and IMS matching, 9/9C, composition and QRMP, JSON export; GSP filing, e-invoice and e-way bill once a GSP is chosen (💳, needs approval) | **Done** except GSP filing, e-invoice and e-way bill (need approval) |
| 9.5 | Platform owner books: subscription payments posted automatically, GST invoices to companies, deferred revenue, gateway reconciliation | **Done** |
| 9.6 | Advanced compliance: TDS/TCS, bank statement import and reconciliation, multi-currency, fixed assets and depreciation, Tally XML export | **Done**: fixed assets, Tally export, bank reconciliation, TDS, foreign-currency exports (imports, revaluation and TCS left, see docs/ACCOUNTING.md) |

## Phase 8 — Hardening and launch (Gate F)
**Changed by the owner on 2026-12-01 (ADR-0003):** self-host on the owner's PC behind a Cloudflare Tunnel instead
of Google Cloud. No cloud spend. The Google Cloud plan below stays as the later upgrade path.

| Step | What | Status |
|---|---|---|
| 8.1 | `docker-compose.selfhost.yml`: production settings, restart policies, nothing published except 127.0.0.1:8080, tunnel container | **Done** |
| 8.2 | Local file storage with HMAC-signed links (`STORAGE_BACKEND=local`) | **Done** |
| 8.3 | Daily jobs container (cleanup, billing sweep, Razorpay reconciliation); nightly backup container | **Done** |
| 8.4 | Razorpay live: webhook headers pass through the web proxy; owner enters live keys | **Done** (keys: owner) |
| 8.5 | Runbook `operations/SELF_HOSTING.md`: Windows auto-start, tunnel, backups, restore drill | **Done** |
| ⏳ | Owner: Cloudflare tunnel + hostname, `.env.production`, Razorpay live webhook; first start; restore drill | Waiting for owner |
| ⏳ | **Check-in: Gate F** | After the site is live |

Later, on Google Cloud (💳, needs approval): staging + production projects; external HTTPS load balancer, Cloud
Armor, custom domain; Cloud Monitoring alerts and uptime checks; billing budgets; Cloud SQL HA decision.
