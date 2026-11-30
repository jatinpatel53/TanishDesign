# Phase 7 check-in: billing, entitlements and inventory

Status: **waiting for the owner's review.** Nothing was created or changed on Google Cloud, and no real payment
provider is connected (the owner chose "decide later"), so no money can move.

## 1. Scope completed
| Requirement (prompts/07) | Where |
|---|---|
| Plans, subscriptions, entitlements, usage limits | `plans`, `subscriptions` (migration 0013); `app/billing/entitlements.py`; members (with pending invitations), active projects and documents per month checked in the API before the change is made (402 `plan_limit_reached`) |
| Payment provider adapter, no provider in domain logic | `app/billing/providers.py`: `PaymentProvider` protocol (checkout, verify webhook, list payments) and provider-neutral event types; only the built-in `TestProvider` exists, and settings refuse it in production |
| Webhook signature verification | HMAC-SHA256 over timestamp and body, 300 s tolerance; missing, wrong or old signatures get 400 and nothing is stored |
| Idempotency and replay protection | every event stored before processing, unique per provider and event id; a repeat returns `duplicate`; the same id with a different body is rejected (`event_id_reused`); payments unique per provider payment id |
| Payment reconciliation | `service.reconcile()`: payments missing here, missing at the provider, or with a different amount or status; platform console "Check now" and `python -m app.billing.admin reconcile` |
| Tenant billing page | `/app/billing`: plan, usage meters, plans, trial, test checkout, cancel at period end, payments |
| Platform admin controls | `/app/platform` and `/api/v1/platform/*`: plans (price and limits frozen once active), default plan, companies with usage and free plan grants, payment messages, reconciliation; admins granted from the command line only |
| Inventory with append-only movements and transactional balances | migration 0014: `stock_movements` ledger and `stock_balances` maintained by a database trigger in the same transaction, row-locked, never below zero; reversals instead of edits; `/app/inventory` |
| Supplier quote and purchase requests ("only if schedule permits") | **Not built** (see §7) |
| Tests for entitlements, duplicate webhooks, reconciliation, inventory invariants | `tests/test_billing.py`, `tests/test_inventory.py` (§5) |

## 2. Files
- Backend: `migrations/versions/0013_billing.py`, `0014_inventory.py`; `app/billing/` (entitlements, providers,
  service, router, platform, admin); `app/inventory/router.py`; `app/db/models.py`; `app/core/config.py`
  (`payment_provider`, `payment_webhook_secret`, tolerance); `app/audit/service.py` (15 actions); limit checks in
  `app/crm/projects.py`, `app/tenancy/router.py`, `app/documents/router.py`; `app/main.py`.
- Frontend: `app/app/billing/page.tsx`, `components/billing/BillingPanel.tsx`, `app/app/platform/page.tsx`,
  `components/billing/PlatformConsole.tsx`, `lib/billing.ts`; `app/app/inventory/page.tsx`,
  `app/app/inventory/[id]/page.tsx`, `components/inventory/InventoryBoard.tsx`, `StockItemView.tsx`,
  `lib/inventory.ts`; menu items "Plan & billing", "Inventory" and, for platform owners, "Plans & companies".
- Tests: `tests/test_billing.py`, `tests/test_inventory.py`; `scripts/smoke.py` (12 new checks).
- Docs: `docs/API_CONVENTIONS.md` (billing, platform, inventory), `docs/DATABASE_AND_DATA_MODEL.md`,
  `docs/OPEN_DECISIONS_REGISTER.md` (4 and 10), `roadmap/GCP_BUILD_PLAN.md`.

## 3. Database
- `0013`: plans, subscriptions, payment_events, payments, each with guard triggers (no deletes; frozen fields;
  allowed status changes only). Uses the existing `platform_admins` table.
- `0014`: warehouses, inventory_items, stock_balances, stock_movements; posting trigger, append-only trigger,
  balance write guard, composite tenant foreign keys.
- Both tested up, down and up again. Head is `0014`; `/readyz` reports it.

## 4. API and screens
Full list in `API_CONVENTIONS.md`. Screens: Organization → Plan & billing; Stock → Inventory (list, warehouses,
add item from the catalogue or by name; item page with Receive, Issue, Transfer, Adjust and the ledger with
Reverse); Platform → Plans & companies (platform owners only).

## 5. Tests
- `pytest -q`: 210 passed, 1 skipped. New: 6 billing, 3 inventory.
  - Billing: platform API hidden (404) from non-admins; frozen plans; limits for projects (including reopening),
    members (pending invitations count, re-invite fits) and documents; paid checkout through a signed webhook;
    duplicate delivery processed once; bad, missing and expired signatures; reused event id; amount mismatch kept
    for review; reconciliation (match, then a provider-only payment found); failed renewal → past due; viewer
    cannot subscribe; database guards; one trial per company; cancel with stale lock version; sweep; free grant;
    test provider refused in production; month-end date arithmetic.
  - Inventory: balance = sum of movements = last running balance, checked after every scenario; oversell refused
    with nothing changed; transfers all or nothing; idempotent retry posts once; reversal once, never of a
    reversal, refused if it would go negative; **two concurrent issues of 60 from 100: the second waits for the
    first and is refused**; direct SQL updates and deletes of the ledger and balances refused; roles and tenant
    isolation.
- `ruff check .`, `ruff format --check .`, `mypy app engine`: clean. `npx tsc --noEmit`, `npx eslint src scripts`,
  `npm run test:geometry`, `npm run build`: clean.
- `scripts/smoke.py`: 90 checks pass (78 before).
- Browser run (Chrome, desktop and phone width): admin granted from the command line, plans made in the console,
  company hits the project limit, chooses Professional, test payment declined then paid, limit lifted, cancel at
  period end; reconciliation "All 2 payments match"; inventory from empty: two warehouses, item from the
  catalogue, receive 100 with cost, issue 30, oversell refused, transfer 20, adjust −2 with reason, transfer
  reversed (68 on hand). No console errors, no sideways scrolling on a phone.

## 6. Security and tenant isolation
Billing changes are owner/admin only; payments are hidden from other roles. Webhooks are the only unauthenticated
write: signed, time-limited, size-limited, stored before processing and idempotent. The platform API answers 404
to everyone without an active `platform_owner` row, and that row can only be added from the server command line.
The test checkout endpoint is disabled in production, and the app refuses to start in production with the test
provider. Inventory: other companies get 404 for warehouses, items and movements, and composite foreign keys stop
cross-company references in the database itself. Audit entries for plans, subscriptions, grants and stock
movements carry no personal data.

## 7. Known limits and risks
- **No real payment provider.** Choosing one (Razorpay, Stripe, Cashfree, …) means adding one adapter class and
  its webhook secret; domain logic does not change. Until then customers cannot actually pay.
- The test provider's ledger is in memory: reconciliation with it is only meaningful within one API process.
- Changing from one paid plan to another starts the new plan when it is paid; the old plan ends then, with no
  proration or credit. Moving to a free plan is done by cancelling.
- No invoices or GST invoices are produced; those normally come from the provider.
- The sweep (trial end, cancellations, past-due expiry) runs from the command line; Cloud Scheduler needs
  hosting approval.
- Plans are not created automatically. Until a platform owner makes an active default plan, no limits apply.
- **Stock is not yet a BOM price source**, and there are no reservations: open decision 10 (who sees JNM stock)
  decides how it should work. Supplier quote and purchase requests were not built.
- Inventory unit cost is recorded on receipts only, in INR from the screen; there is no stock valuation report.

## 8. Manual steps
On the PC: apply the patch, then `docker compose up -d --build`. The API runs migrations 0013 and 0014 on start.
To use the platform console, register a user, then run
`docker compose exec api python -m app.billing.admin grant-admin <that email>` and reload.

## 9. Phase 7 check-in list
- [x] Plans, subscriptions, server-side limits (tested)
- [x] Provider-neutral adapter; webhook signatures, idempotency, replay protection (tested)
- [x] Reconciliation (tested)
- [x] Billing page and platform console (browser run)
- [x] Inventory with append-only ledger and transactional, never-negative balances (tested, including concurrency)
- [ ] A real payment provider (owner decision)
- [ ] Stock as a BOM price source; supplier quote and purchase requests (later)
- [ ] Owner review of the screens

## 10. Commits and next phase
Local commits: step 7.1/7.2, step 7.3, step 7.4, docs. Phase 8 (hardening and launch, Gate F) creates real
Google Cloud projects and costs money, so it needs this check-in accepted and explicit approval for the spend.
