# Phase 7 check-in: billing, entitlements, inventory and purchasing

Status: **waiting for the owner's review.** Nothing was created or changed on Google Cloud. On 1 Dec 2026 the owner
chose **Razorpay** and decided that **TSD stock is visible only to companies the owner allows**; both are built
(§11). No Razorpay keys are in the code or the repository: the owner enters them, so no money moves until then.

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
| Supplier quote and purchase requests ("only if schedule permits") | Built in step 7.5 (owner asked to complete Phase 7): migration 0015, `app/procurement/router.py`, `/app/purchasing`. Requests with approval, quotes from several suppliers compared line by line, purchase orders from the chosen quote or direct, receiving into stock |
| Tests for entitlements, duplicate webhooks, reconciliation, inventory invariants | `tests/test_billing.py`, `tests/test_inventory.py`, `tests/test_procurement.py` (§5) |

## 2. Files
- Backend: `migrations/versions/0013_billing.py`, `0014_inventory.py`, `0015_procurement.py`; `app/procurement/router.py`; `app/billing/` (entitlements, providers,
  service, router, platform, admin); `app/inventory/router.py`; `app/db/models.py`; `app/core/config.py`
  (`payment_provider`, `payment_webhook_secret`, tolerance); `app/audit/service.py` (30 actions); limit checks in
  `app/crm/projects.py`, `app/tenancy/router.py`, `app/documents/router.py`; `app/main.py`.
- Frontend: `app/app/billing/page.tsx`, `components/billing/BillingPanel.tsx`, `app/app/platform/page.tsx`,
  `components/billing/PlatformConsole.tsx`, `lib/billing.ts`; `app/app/inventory/page.tsx`,
  `app/app/inventory/[id]/page.tsx`, `components/inventory/InventoryBoard.tsx`, `StockItemView.tsx`,
  `lib/inventory.ts`; `app/app/purchasing/` (list, `requests/[id]`, `orders/[id]`), `components/procurement/`
  (PurchasingBoard, RequestView, OrderView, StatusBadge), `lib/procurement.ts`; menu items "Plan & billing",
  "Inventory", "Purchasing" and, for platform owners, "Plans & companies".
- Tests: `tests/test_billing.py`, `tests/test_inventory.py`, `tests/test_procurement.py`; `scripts/smoke.py` (22 new checks).
- Docs: `docs/API_CONVENTIONS.md` (billing, platform, inventory, purchasing), `docs/DATABASE_AND_DATA_MODEL.md`,
  `docs/OPEN_DECISIONS_REGISTER.md` (4 and 10), `roadmap/GCP_BUILD_PLAN.md`.

## 3. Database
- `0013`: plans, subscriptions, payment_events, payments, each with guard triggers (no deletes; frozen fields;
  allowed status changes only). Uses the existing `platform_admins` table.
- `0014`: warehouses, inventory_items, stock_balances, stock_movements; posting trigger, append-only trigger,
  balance write guard, composite tenant foreign keys.
- `0015`: purchase_requests and lines, quote_requests and quote_lines, purchase_orders and lines, and
  `stock_movements.purchase_order_line_id`; triggers for allowed status changes, draft-only line edits, quote
  lines on their own request, and receipts that keep each order line's received quantity equal to the ledger.
- `0016`: `provider_plans` (Razorpay plan id per plan of ours; never changed or deleted).
- `0017`: `tsd_stock_settings` (which company is TSD), `tsd_stock_access` (grants, revoked but never deleted,
  one open grant per company), `inventory_items.shared` and `partner_price`, `bom_lines.tsd_item_id` and the
  `tsd_inventory` price source.
- All tested up, down and up again. Head is `0017`; `/readyz` reports it.

## 4. API and screens
Full list in `API_CONVENTIONS.md`. Screens: Organization → Plan & billing; Stock → Inventory (list, warehouses,
add item from the catalogue or by name; item page with Receive, Issue, Transfer, Adjust and the ledger with
Reverse); Stock → Purchasing (requests and orders; request page with approval and the supplier quote comparison;
order page with issue, receive, close short or cancel, and deliveries); Platform → Plans & companies (platform
owners only).

## 5. Tests
- `pytest -q`: 212 passed, 1 skipped (on the PC the storage test also runs). New: 6 billing, 3 inventory,
  2 purchasing.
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
  - Purchasing: request → submit → approval rules (viewer cannot raise; engineer and buyer cannot approve; admin
    cannot approve their own; reject needs a reason) → quotes from two suppliers with the lowest price per line →
    order from a quote (idempotent, one order per quote, request becomes ordered) → issue → receive part, over
    receipt refused, idempotent retry → received → a receipt reversed in Inventory puts the order back to part
    received → close short; direct orders; line and received-quantity edits refused by the database; another
    company sees nothing; received quantities always equal the ledger.
- `ruff check .`, `ruff format --check .`, `mypy app engine`: clean. `npx tsc --noEmit`, `npx eslint src scripts`,
  `npm run test:geometry`, `npm run build`: clean.
- `scripts/smoke.py`: 100 checks pass (78 before Phase 7).
- Browser run (Chrome, desktop and phone width): admin granted from the command line, plans made in the console,
  company hits the project limit, chooses Professional, test payment declined then paid, limit lifted, cancel at
  period end; reconciliation "All 2 payments match"; inventory from empty: two warehouses, item from the
  catalogue, receive 100 with cost, issue 30, oversell refused, transfer 20, adjust −2 with reason, transfer
  reversed (68 on hand); purchasing from empty: request with two lines submitted and approved, two suppliers
  quoted, lowest prices marked, order from the cheaper cable quote, issued, 120 of 200 m received with a delivery
  note. No console errors, no sideways scrolling on a phone.

## 6. Security and tenant isolation
Billing changes are owner/admin only; payments are hidden from other roles. Webhooks are the only unauthenticated
write: signed, time-limited, size-limited, stored before processing and idempotent. The platform API answers 404
to everyone without an active `platform_owner` row, and that row can only be added from the server command line.
The test checkout endpoint is disabled in production, and the app refuses to start in production with the test
provider. Inventory: other companies get 404 for warehouses, items and movements, and composite foreign keys stop
cross-company references in the database itself. Audit entries for plans, subscriptions, grants and stock
movements carry no personal data. Purchasing: other companies get 404 for requests and orders and cannot use
another company's items, suppliers or warehouses; supplier quotes stay private to the company.

## 7. Known limits and risks
- **Razorpay is built but not yet tried against Razorpay itself.** Tests use a mocked Razorpay API. A real test
  payment needs the owner's test-mode keys and a public webhook URL (hosting, or a tunnel for a local try).
- The test provider's ledger is in memory: reconciliation with it is only meaningful within one API process.
- Changing from one paid plan to another starts the new plan when it is paid; the old plan ends then, with no
  proration or credit. Moving to a free plan is done by cancelling.
- No invoices or GST invoices are produced; those normally come from the provider.
- The sweep (trial end, cancellations, past-due expiry) runs from the command line; Cloud Scheduler needs
  hosting approval.
- Plans are not created automatically. Until a platform owner makes an active default plan, no limits apply.
- TSD stock matches BOM lines by catalogue product, so TSD's items must use products from the shared (global)
  catalogue; an item linked to TSD's private product will show in the TSD stock list but never match a partner's
  BOM line. Partner prices are INR before tax. No reservations: two partners can plan on the same stock.
- Purchasing is basic: quotes are typed in by the buyer (no email to suppliers), totals are before tax (no GST
  lines), no PDF purchase order yet, one currency per comparison, and a recorded quote does not update the
  supplier price list on its own.
- Inventory unit cost is recorded on receipts only, in INR from the screen; there is no stock valuation report.

## 8. Manual steps
On the PC: apply the patch, then `docker compose up -d --build`. The API runs migrations up to 0015 on start.
To use the platform console, register a user, then run
`docker compose exec api python -m app.billing.admin grant-admin <that email>` and reload.

## 9. Phase 7 check-in list
- [x] Plans, subscriptions, server-side limits (tested)
- [x] Provider-neutral adapter; webhook signatures, idempotency, replay protection (tested)
- [x] Reconciliation (tested)
- [x] Billing page and platform console (browser run)
- [x] Inventory with append-only ledger and transactional, never-negative balances (tested, including concurrency)
- [x] A real payment provider: Razorpay (tested against a mocked Razorpay API; the owner enters keys)
- [x] Supplier quote and purchase requests, purchase orders and receiving (tested, browser run)
- [x] TSD stock shared only with allowed companies, and as a BOM price source (tested, browser run)
- [ ] Stock reservations (later)
- [ ] Owner review of the screens

## 10. Commits and next phase
Local commits: step 7.1/7.2, step 7.3, step 7.4, docs, step 7.5. Phase 8 (hardening and launch, Gate F) creates real
Google Cloud projects and costs money, so it needs this check-in accepted and explicit approval for the spend.

## 11. Owner decisions of 1 Dec 2026 (built after the first check-in)
**Razorpay** (`app/billing/razorpay.py`, migration 0016). Choosing a paid plan opens Razorpay's hosted payment
page; the plan starts when Razorpay's signed webhook confirms the first charge, renewals move the period on, failed
renewals put the company past due, and cancelling stops charges at Razorpay at the end of the cycle. Replacing a
plan cancels the old Razorpay subscription so nobody is charged twice; if Razorpay cannot be reached the change is
refused and nothing changes. Reconciliation reads Razorpay's payments. Tests: `tests/test_razorpay.py` (4).

To try it (owner only, nothing here enters keys):
1. In the Razorpay dashboard, switch to **Test mode**, open Account & Settings → API keys, and generate a key.
2. Add a webhook (Account & Settings → Webhooks) for `https://<your app address>/api/v1/billing/webhooks/razorpay`
   with the events `subscription.charged`, `subscription.pending`, `subscription.halted`,
   `subscription.cancelled`, `subscription.completed`, and type a secret of your own.
3. Put `PAYMENT_PROVIDER=razorpay`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` and `PAYMENT_WEBHOOK_SECRET` in
   `.env` (never committed) and restart. Razorpay can only reach the webhook once the app is hosted (Phase 8) or
   through a tunnel.

**TSD stock** (`app/tsd/`, migration 0017). In Plans & companies → TSD stock, the platform owner names TSD's
company and allows or removes each company (with a note and full history; every change is audited). In TSD's
company, an owner or admin ticks "Show to companies allowed TSD stock" and sets a partner price on each stock
item. Allowed companies get a "TSD stock" menu entry with on-hand quantities and prices, and see TSD stock in the
BOM price picker; a new BOM line starts on TSD stock when it has enough and is cheaper than the best before-tax
offer. Removing access makes those draft lines ask for another price before release; released BOMs keep their
frozen price. Tests: `tests/test_tsd_stock.py`.

Also fixed: the BOM table was slightly wider than its card, which hid the remove-line button and cut off the
price picker on a laptop screen.

Checks after this work: `pytest` 217 passed, 1 skipped (218 on the PC with the storage test); ruff, mypy, tsc,
eslint and build clean; smoke 104 checks; browser run (platform grant, sharing an item, partner's TSD stock page
on desktop and phone, BOM price picker) with no console errors and no sideways scrolling.
