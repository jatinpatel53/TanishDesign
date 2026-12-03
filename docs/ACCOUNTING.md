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

## Documents (9.2, migration 0025)

- **Sales invoices.** Drafted by owners, admins and sales; issued and cancelled by owners and admins. Drafts can be
  changed or discarded. Issuing recomputes tax, takes the next `INV/<FY>/<n>` number and posts the entry; after that
  the only change Postgres allows is issued to cancelled (a reversing entry, refused while receipts are set against
  it). Place of supply: the one given, else the customer's GSTIN state, the site's, the customer's, the company's.
  Same state as the company: CGST + SGST at half the rate each; otherwise IGST. Tax is rounded per line to the paisa
  and the total to the rupee with a round-off line. A composition or unregistered company issues a bill of supply
  with no GST. A tax invoice needs HSN/SAC on every line. A released BOM can be invoiced whole or by a percentage
  (milestone billing). The PDF prints from the stored values, with a DRAFT or CANCELLED mark.
- **Supplier bills** (owners, admins, procurement) post to payables, one per supplier invoice number. Input credit
  is taken only when the company is regular GST registered and the supplier's GSTIN is given; otherwise the GST is
  part of the cost. A purchase order can prefill a bill.
- **Expenses** are paid on the spot from a bank or cash account.
- **Receipts and supplier payments** are set against the oldest open invoices or bills, against the ones picked, or
  kept as an advance. Postgres refuses an allocation above the document's total or the payment's amount.
- **Reports:** customer and supplier balances with ageing, customer statement, cash and bank book, sales, purchase
  and expense registers (CSV), GST summary, and profit by project read from ledger lines that name a project.

Screens: Accounting → Overview, Invoices, Receipts & payments, Bills & expenses, Reports, Books; and "Invoice the
customer" on a released BOM.

## Advanced books (9.3, migration 0026)

- **Credit notes** (to a customer, against an issued invoice) and **debit notes** (to a supplier, against a
  posted bill), numbered `CN/<FY>/<n>` and `DN/<FY>/<n>`. A credit note reverses income and output GST; a debit
  note reverses cost and, when the bill's input credit was claimed, input GST. The part that fits in the
  document's unpaid balance is set against it; the rest stays on the party's account. Postgres refuses notes
  that total more than the document, and receipts plus credits above it. Invoices and bills with live notes
  cannot be cancelled. Notes feed balances, statements and the GST summary.
- **Profit and loss** by Schedule III group for any period; **balance sheet** at any date, with income and
  expense not yet closed shown as "Profit not yet closed"; **cash flow** (direct method, classed by the other
  side of each bank or cash entry: equity and borrowings are financing, fixed assets investing, the rest
  operating); **day book** with every line.
- **Year-end close**: one `YC` entry on 31 March moves income and expense balances to retained earnings and locks
  the books to that date. Years close in order. The owner can reopen the latest closed year, which reverses the
  closing entry and moves the lock date back a day. P&L leaves closing entries and their reversals out.
- **Chart of accounts editor**: add accounts of any type, rename, regroup, deactivate (not app-used accounts).

## Roles

Owners and admins keep the books. Any member can read `/status`. The fixed role list has no accountant role; adding
one needs an ADR.

## Default chart of accounts

`app/accounting/chart.py` holds the default chart: Indian Schedule III groups for a solar EPC business, with the
system accounts the app posts to (cash, bank, receivables, payables, input/output CGST/SGST/IGST, RCM, TDS,
advances, sales, service income, purchases, round-off and the rest).

## GST returns (9.4, migration 0027)

Accounting → GST returns. Set how the company files first (`gst_filing`: monthly, or quarterly under QRMP; a
composition company gives its `composition_rate` instead). Both stay empty until set, so no return is prepared on
a guess. The calendar shows each period's returns and due dates (GSTR-1 11th, or 13th after the quarter; GSTR-3B
20th, or 22nd/24th by state under QRMP; CMP-08 18th after the quarter).

- **GSTR-1** from issued invoices and credit notes dated in the period: b2b, b2cl (inter-state to unregistered
  above Rs 1 lakh), b2cs (by place of supply and rate), cdnr, cdnur, nil, HSN summary split B2B and B2C (Table 12),
  documents issued with cancelled counts (Table 13). Download as the portal's offline-tool JSON.
- **GSTR-3B**: 3.1(a) outward taxable, 3.1(c) nil, 3.2 inter-state supplies to unregistered persons by state,
  4 input credit (bills and expenses with credit claimed, less debit notes), 5 nil/exempt inward, and the tax
  payable after setting off credit in the Rule 88A order (IGST credit first; CGST and SGST never cross).
- **CMP-08** for composition: turnover less credit notes times the composition rate, half CGST, half SGST.
- **Record as filed** (date and ARN) freezes what was prepared. A filed GSTR-1 or CMP-08 locks sales documents
  dated in its period (409 `gst_period_filed`): correct them with a credit note in an open period.
- **GSTR-1A** (Advanced): reopen a filed GSTR-1 once, before the period's GSTR-3B is filed; the app lists the
  documents added or changed since the filed GSTR-1; recording GSTR-1A as filed locks the period again.
- **GSTR-2B and IMS** (Advanced, migration 0028): upload the month's GSTR-2B JSON from the portal. Each supplier
  document is matched to a bill by supplier GSTIN and invoice number (ignoring case, spaces, slashes and dashes):
  matched, amounts differ (over Rs 1), not in books, or a bill with credit claimed that is not in 2B. Accept,
  reject (with a reason) or keep pending per document, to take on the portal's IMS. Uploading again updates amounts
  and keeps the actions. GSTR-3B shows the credit available in 2B next to the credit in the books.
- **GSTR-9 and GSTR-9C** (Advanced): worksheets for the financial year (Tables 4, 5, 6, 7, 8, 9 and 17 HSN) from
  the books, imported 2B and filed GSTR-3Bs, and the reconciliation of turnover, output tax and input credit in the
  books against GSTR-9. Fill the portal forms from them; GSTR-9C can be recorded only after GSTR-9.
- Known gaps: nil, exempt and non-GST supplies are all reported as nil-rated; advances (Table 11) and reverse
  charge are not reported yet; credit for late bills follows the bill date.

## GST filing through a GSP

Filing straight to the GST portal, e-invoice (IRN) and e-way bills go through a GST Suvidha Provider (GSP). That
needs a contract and has a cost, so it needs the owner's approval. Until then, the app prepares the portal JSON.

## Platform owner books (9.5, migration 0029)

The platform's own accounts are kept in this app, in the books of one company the platform owner chooses (Platform
console → Platform books). Only platform admins see these controls; the books are read and changed with the normal
accounting screens by that company's owner. Set-up adds three system accounts to that company: 1250 Payment gateway
clearing (bank), 2450 Subscription revenue received in advance (liability) and 4400 Subscription income.

- **Every captured INR subscription payment is posted automatically**, after the payment webhook and on "Post now":
  a GST invoice to the paying company (its legal name, GSTIN and state from its own books when it keeps them here,
  otherwise unregistered with the platform's state as place of supply), with the chosen SAC code, crediting revenue
  received in advance; and a receipt into gateway clearing allocated to it. The amount paid is the invoice total:
  GST is carved out of it (taxable = amount × 100 / (100 + rate)), with any paisa difference on round-off. A platform
  company that is not registered for regular GST issues bills of supply.
- Posting is once per payment. A payment that cannot be posted (before the books start, locked period, GSTR-1
  filed) is kept as failed with the reason and retried on each sync; a posting problem never fails the webhook.
- **Revenue recognition**: each invoice's taxable value is earned day by day over the period the payment covers
  (on the payment date when it has no period). "Recognise" up to a date posts one entry, Dr received in advance,
  Cr Subscription income. Run it at each month end before closing.
- **Gateway payouts**: Dr bank (amount paid in), Dr Bank charges (fees kept, including GST on fees), Cr gateway
  clearing. Refused when more than the clearing account holds. Claim the input GST on fees with a journal.
- **Reconciliation** lists every payment with its invoice, failures, refunds and foreign-currency payments.
- Known gaps: refunds are listed but the credit note and the refund payment are entered by hand. Choose
  Subscription income on the credit note: the invoice's revenue keeps being recognised over its period, so income
  nets to zero once that period is recognised, though received in advance reads high until then. Foreign-currency
  payments wait for multi-currency (9.6). The platform company can only be changed before any payment is posted.

## Fixed assets and Tally export (9.6a, migration 0030, Advanced)

- **Fixed asset register** (Accounting → Fixed assets). Post the purchase as usual (supplier bill, expense or journal
  to a fixed-asset account), then add the asset with its cost, put-to-use date, salvage value and method: straight
  line (SLM, on cost less salvage) or written-down value (WDV, on the value at the start of each financial year), at
  a yearly rate. Choose the rate your accountant uses (Companies Act useful lives, or Income-tax block rates); the
  Income-tax half-rate rule for assets used under 180 days is not applied.
- Assets in use before the books start take their depreciation so far, which must match the accumulated
  depreciation in the opening balances; they are depreciated from the books' first day.
- **Depreciation** is posted for all active assets up to a date, by days (365 a year), in one entry: Dr
  Depreciation, Cr Accumulated depreciation. Nothing goes below salvage value. The latest run can be undone (its
  entry is reversed and the assets go back), unless an asset in it has since been disposed of.
- **Disposal** charges depreciation up to the date, then posts Dr bank or cash (amount received), Dr accumulated
  depreciation, Cr the asset's cost, and the difference to Profit (4310) or Loss (6110) on sale of fixed assets,
  created when first needed. GST charged on the sale of an asset is not posted here; add it with a journal.
- An asset can be deleted only if it was never depreciated.
- **Tally export** (Accounting → Books): the ledgers and every voucher in a period (at most a year) as Tally XML.
  Accounts map to Tally's groups (Bank Accounts, Sundry Debtors, Duties & Taxes, Sales Accounts, Indirect
  Expenses...). Receivable and payable lines become one ledger per customer or supplier. Invoices, bills, receipts,
  payments and notes become Sales, Purchase, Receipt, Payment, Credit Note and Debit Note vouchers; everything else
  is a Journal. Import with Gateway of Tally > Import > Vouchers.

## Bank reconciliation (9.6b, migration 0031, Advanced)

- **Import** the bank's CSV statement for a bank account (Accounting → Bank reconciliation), up to 2 MB. The header
  row is found by its column names, after any lines about the account: date (transaction date before value date),
  narration, cheque or reference number, withdrawal and deposit (or one amount with a Dr/Cr column), and closing
  balance. Dates like 02/05/26, 02-05-2026, 2026-05-02 and 05-Jun-2026 and amounts like 1,23,456.70, (10.00) or
  500 Dr are read. Rows without a date (totals, footers) are skipped and reported. Importing an overlapping
  statement again skips the lines already there.
- **Matching** is one statement line to one journal line on that bank account for the same amount. After each
  import, a line is matched automatically when exactly one open entry in the books has that amount within 7 days
  (or exactly one of those mentions the statement's reference). Otherwise match it by hand, or **post** it to an
  account (bank charges, interest, a tax payment): the entry is dated the statement date and matched. Customer
  receipts and supplier payments are recorded on their own screens, then matched. A line that will never be in
  the books can be ignored.
- **The reconciliation** on a date: balance in the books, less deposits in the books not yet on the statement,
  plus payments in the books not yet on the statement (cheques not presented), plus statement lines not yet in the
  books, gives the balance the statement should show; the difference from the statement's balance is what is left
  to find. An entry and its reversal that are both unmatched cancel out and are not listed.

## TDS (9.6c, migration 0032, Advanced)

Rates are those of the section 393 tables of the Income-tax Act 2025 for FY 2026-27, kept in
`backend/app/accounting/tds.py` (`SECTIONS`); review them when the Finance Act changes. Covered:
contractors (old 194C, 1% for individuals and HUFs, 2% for others), professional fees (194J(b), 10%), technical
fees (194J(a), 2%), rent of plant (194I(a), 2%) and of buildings (194I(b), 10%), commission (194H, 2%) and
purchase of goods (194Q, 0.1%). Without a PAN the rate is 20% (5% for goods).

- **Deduct** on a supplier bill (Accounting → TDS): on the value before GST, rounded to the rupee. The PAN defaults
  to the one inside the supplier's GSTIN; its fourth letter decides individual/HUF or other. The deduction settles
  that part of the bill: Dr Trade payables, Cr TDS payable. One deduction per bill; thresholds are shown, not
  enforced, because they depend on payments outside these books.
- **Deposit** a month's deductions with the challan number and BSR code: Dr TDS payable, Cr bank. Due by the 7th
  of the next month (30 April for March). If late, interest of 1.5% a month or part, counted in calendar months
  from the deduction, is worked out per deduction and posted to Interest on late payment of taxes (6210).
- **TDS suffered**: a customer deducted TDS from an invoice. It settles that part of the invoice (Dr TDS
  receivable, Cr Trade receivables) and counts as paid on the invoice; check it against Form 26AS / AIS.
- Deductions not yet deposited can be cancelled (the entry is reversed and the bill is open again); TDS settlements
  cannot be cancelled from the receipts and payments screen.
- **Register** per financial year, and the quarterly statement data as CSV per quarter (deductee, PAN or
  PANNOTAVBL, section, payment code, amounts, challan and BSR), to fill the return utility.
- Not covered: salary TDS (section 392), TDS on payments to non-residents, lower-deduction certificates, and
  generating the return file itself. **TCS**: TCS on sale of goods (old 206C(1H)) was withdrawn from 1 April 2025.
  The TCS that remains (scrap, motor vehicles over ₹10 lakh and similar) rarely applies to a solar EPC company;
  post it with a journal to TDS payable.

## Multi-currency exports (9.6d, migration 0033)

The books stay in rupees. An **export invoice** can be raised in a foreign currency (USD, EUR, GBP and others)
at an exchange rate you give: its place of supply is 97 (outside India), the lines keep the foreign price, and
every amount is also held in rupees at that rate (not rounded to the rupee, since the customer pays the foreign
total). Zero-rated exports under LUT carry 0% GST and the LUT reference; exports with payment of IGST carry IGST.
The PDF shows both totals, the rate and the export declaration.

- **Receipts** for these invoices are recorded in the foreign currency at the rate the bank applied (Record a
  receipt on the invoice). The rupees received are the foreign amount at that rate; the invoice is cleared at its
  own rate; the difference is posted to Exchange gain (4500) or Exchange loss (6300). Paying the whole foreign
  balance clears the invoice in full. Rupee receipts do not settle foreign invoices.
- **GST returns**: exports go to GSTR-1 table 6A (`exp`, WPAY or WOPAY) and HSN, and to GSTR-3B 3.1(b) zero-rated
  supplies; IGST on exports with payment is part of the tax payable.
- Not yet: credit notes on foreign invoices (refused; use a journal), shipping bill details for goods exports
  (add them on the portal), year-end revaluation of open foreign receivables, foreign-currency supplier bills
  (imports), and foreign-currency subscription payments in the platform books.
