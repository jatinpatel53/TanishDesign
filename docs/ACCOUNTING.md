# Accounting and GST engine (Phase 9)

Approved by the owner on 3 Dec 2026. One accounting engine serves every company and the platform owner. Each
company's plan decides how much of it they get.

## Tiers

`plans.accounting_tier` is `none`, `basic` or `advanced`. Existing plans start at `basic`. Unlike price and
limits, the tier is not frozen, so the owner can change it on an active plan from Platform > Plans. When billing
is not set up (no default plan), nothing is limited and companies get `advanced`, the same as every other limit.

Both tiers write to the same double-entry ledger. A company that upgrades keeps its history. A company that
downgrades loses access to Advanced screens, but nothing is deleted and its books still balance.

A feature the plan does not include answers **402 `plan_upgrade_required`** with
`details: {feature, required_tier, current_tier}`. `GET /api/v1/accounting/status` lists every feature and whether
the plan includes it, so screens can hide what is missing.

| Area | Basic | Advanced |
|---|---|---|
| Books set-up, GST details, chart of accounts (read) | Yes | Yes |
| Bank and cash accounts | Yes | Yes |
| Read the journal | Yes | Yes |
| Own accounts, sub-accounts | No | Yes |
| Manual journals and reversals | No | Yes |
| Lock date (period close) | No | Yes |
| Trial balance, account ledger | No | Yes |
| Invoices, receipts, expenses, supplier bills, balances, cash book (9.2) | Yes | Yes |
| P&L, balance sheet, cash flow (9.3) | No | Yes |
| GSTR-1 / 3B prepare and JSON export (9.4) | Yes | Yes |
| GSTR-1A, 2B/IMS matching, 9/9C, GSP filing, e-invoice, e-way bill (9.4) | No | Yes |
| TDS/TCS, bank reconciliation, multi-currency, fixed assets, Tally export (9.6) | No | Yes |

## Ledger rules (enforced in Postgres, migration 0024)

- `journal_entries` + `journal_lines`. At commit, every entry must have two or more lines and debits = credits =
  `total`. Deferred constraint triggers check this, so code that bypasses the API cannot unbalance the books.
- Append-only. Entries and lines cannot be updated or deleted while the company exists. A mistake is corrected by
  a reversing entry (`source_type = 'reversal'`, `reverses_id`; an entry can be reversed once only). Lines can only
  be added in the transaction that created their entry.
- Every line's account (and project, if any) belongs to the same company, enforced by composite foreign keys.
- No entry before `books_start` or on/before `lock_date`.
- Accounts are deactivated, never deleted. App-used accounts (`system_key`) stay active and keep their type. Any
  account's type is fixed once it has postings.
- Numbering per company, series and Indian financial year: `JV/2026-27/00001`.
- Entries posted by documents (invoices and so on, from 9.2) are reversed by cancelling the document, not from the
  journal.

## Roles

Owners and admins keep the books. Any member can read `/status`. The fixed role list has no accountant role; adding
one needs an ADR.

## Default chart of accounts

`app/accounting/chart.py` holds the default chart: Indian Schedule III groups for a solar EPC business, with the
system accounts the app posts to (cash, bank, receivables, payables, input/output CGST/SGST/IGST, RCM, TDS,
advances, sales, service income, purchases, round-off and the rest).

## GST filing

Filing straight to the GST portal goes through a GST Suvidha Provider (GSP). That needs a contract and has a cost,
so it needs the owner's approval. Until then, Advanced also exports the portal's JSON.
