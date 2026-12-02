# ADR-0004: Supplier marketplace with platform-collected payments

Status: accepted (product owner, 2026-12-03)

## Context
The product owner wants suppliers to register themselves and sell to companies on the platform. Requirements:
- A supplier must never see another supplier's prices or offers.
- Tanish Solar Design earns a 3 % margin on every sale.
- Suppliers pay no fee.

The owner chose these options:
- **Money:** the platform collects the full payment and pays the supplier.
- **Price display:** companies see one price with the margin included.
- **Selling:** both fixed-price listings and requests for quotation (RFQs).
- **Approval:** every supplier is approved by the platform owner before selling.

This reverses the earlier non-goal "Marketplace escrow/payment settlement" in PRODUCT_REQUIREMENTS.md.

## Decision
1. **Supplier accounts are organizations of kind `supplier`.** `organizations.kind` is either `company` or `supplier`; it is set at sign-up and never changes (a database trigger enforces this).
   - Supplier accounts reuse users, memberships, sessions and the existing fixed role list. No new roles were added: `owner`, `admin` and `sales` can sell.
   - `TenantDep` admits companies only, so every existing company endpoint is closed to supplier accounts. Team management uses `AnyTenantDep`, and supplier endpoints use `SupplierDep`.
2. **Approval.** `supplier_profiles` holds:
   - Legal name and GSTIN (one account per GSTIN).
   - Status: `pending`, `approved`, `rejected` or `suspended`, as set by the platform owner.
   - The Razorpay Route linked account (`acc_...`) that payouts go to. Bank details and KYC stay with Razorpay.
3. **Privacy.** Each audience gets its own response schema:
   - **Company:** one price per unit, subtotal, GST and total.
   - **Supplier:** its own prices, GST, withholdings and payout, but never the margin or another supplier's data.
   - **Platform owner:** everything.

   Supplier queries always filter on the signed-in supplier. An invited supplier sees an RFQ's products and delivery place, but not the company's name until it orders. Audit metadata never carries the other side's numbers.
4. **Money.** All amounts are in INR, rounded to the paisa once per line (`app/market/money.py`).
   - The company pays `goods + GST on goods + margin + GST on margin`.
   - The supplier receives `goods + GST on goods − GST TCS − income-tax TDS`.
   - The rates live in `market_settings`: margin 3 %, GST on margin 18 %, TCS 0.5 % and TDS 0.1 %. The owner can change them. Each order keeps the rates it was made with.
   - Database CHECKs enforce both identities. A trigger fixes an order's parties and amounts at creation and writes each payment, transfer and refund reference once.
5. **Payment flow.** It goes through the `MarketPayments` adapter: a built-in test adapter, or Razorpay.
   1. The company pays through a payment link, and a webhook marks the order paid.
   2. The supplier accepts and ships.
   3. The company confirms delivery, or the daily sweep releases the order after `auto_release_days`.
   4. A Route transfer then pays the supplier.

   **Before a transfer:** a cancellation, a supplier decline, or the owner's decision on a dispute refunds the company in full. A payment that arrives after an order was cancelled is refunded automatically, and so is a duplicate payment.

## Consequences
- The platform holds customer money, which brings obligations. **Confirm these with a CA before going live:**
  - Activate Razorpay Route.
  - Register as an e-commerce operator for GST TCS (section 52 CGST Act) and file GSTR-8 monthly.
  - Deduct section 194-O TDS.
  - Issue tax invoices for the margin.
- Tax invoices for goods are issued by the supplier to the company, and the platform's margin is a separate service invoice. The app shows one price, but these documents show the split. The app does not generate these invoices yet.
- **Limit on price privacy:** listing prices (with the margin) are visible to any company account. A supplier that also registers a company account could see competitors' marked-up listing prices. RFQ proposals are never visible to other suppliers.
- Products must exist in the shared catalogue (released global products) before they can be listed or requested.
- The marketplace has no email notifications yet. Suppliers see new RFQs and orders on their dashboard.
