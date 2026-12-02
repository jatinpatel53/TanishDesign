# Database and Data Governance Specification

## Principles
- PostgreSQL 16 is the authoritative source of truth (Cloud SQL for PostgreSQL in hosted environments). Required extensions: `pgcrypto`, `citext` (both supported on Cloud SQL).
- UUID primary keys; UTC `timestamptz`; `numeric` for financial/precision-sensitive quantities.
- Store unit and currency codes explicitly; never rely on UI labels.
- NULL means unknown/not supplied; zero is a real value.
- Product identity, technical specifications, supplier offers and inventory are separate entities.
- Released project revisions, engineering runs, BOMs and commercial documents preserve immutable snapshots.
- Use soft deletion only where justified; prefer explicit lifecycle status and audit history.
- Add indexes for tenant filters, natural keys, status, timestamps and frequent joins.
- Every migration must be reversible where practical and tested against a realistic dataset.

## Core entity groups
### Identity and tenancy
organizations, organization_branding, users, memberships, roles, permissions, membership_roles, invitations, sessions, audit_events.

### Catalogue
product_categories, manufacturers, products, product_specification_versions, product_specification_values, product_documents, product_approvals, compatibility_rules, catalogue_import_jobs, catalogue_import_rows.

### Commercial sourcing
suppliers, supplier_regions, supplier_offers, price_history, tax_rules, currencies, country_standards.

### Inventory
warehouses, inventory_items, stock_movements, stock_balances; purchase_requests, quote_requests, purchase_orders; tsd_stock_settings, tsd_stock_access (TSD stock shared with allowed companies; reservations later).

### CRM and project
customers, customer_contacts, sites, projects, project_revisions, roof_surfaces, roof_obstacles, module_layouts, design_objects.

### Engineering and BOM
engineering_rulesets, calculation_runs, calculation_findings, engineering_approvals, bom_headers, bom_lines, bom_price_snapshots.

### Documents and billing
documents, plans, subscriptions, provider_plans (Razorpay plan ids), payment_events, payments (invoices are the payment provider's; not stored yet).

## Product data model
A `products` row describes stable product identity: manufacturer, category, model/MPN, product status and identifiers.
A `product_specification_versions` row describes a revision of technical data, with status draft/review/approved/retired, effective dates, source and approval metadata. Specification values are stored as JSON keyed by the typed field list in `backend/app/catalogue/specs.py` (unknown = key absent). Migration 0004 adds `manufacturers.owner_organization_id`, `datasheet_file_id` (to `stored_files`), reviewer columns and the one-open-version index.
Typed specification definitions should define key, datatype, unit, category applicability, validation range and whether mandatory. Values are stored in a normalized typed-value model or validated JSONB with a controlled schema. For engineering-critical fields, prefer typed columns or normalized values with database/application validation; do not use arbitrary unvalidated JSON as the only store.
Supplier offer rows describe price and availability for a region/currency/time interval. They do not modify technical specs. Migration 0005 makes every offer private to one organization (`supplier_offers.organization_id`), makes price fields immutable (trigger `guard_supplier_offer`; no deletes), links a replacement to the offer it replaces (`replaces_offer_id`, so the chain is the price history) and forbids overlapping validity for the same organization, supplier, product, region and currency (`ex_offer_no_overlap`, using the `btree_gist` extension). Suppliers gain a normalised name (unique per organization), GSTIN and contact fields.
Inventory stock movements are append-only transactions; balances are derived or maintained transactionally.

Inventory (migration 0014). `warehouses` and `inventory_items` belong to one organization (codes and SKUs unique per organization; one item per catalogue product; never deleted, only deactivated). `stock_movements` is the ledger: kind `receipt`, `issue`, `adjustment`, `transfer_out`, `transfer_in` or `reversal`; signed quantity (never zero); `balance_after`; optional unit cost with currency (receipts); `transfer_id` pairs transfer legs; `reverses_id` (unique) points a reversal at the one movement it undoes; optional `idempotency_key` unique per organization. A `BEFORE INSERT` trigger locks the `stock_balances` row, refuses a result below zero (`ck_stock_not_negative`), updates the balance and sets `balance_after`, all in the posting transaction; another trigger rejects any update or delete of a movement, and `stock_balances` can be written only from inside that trigger. Composite foreign keys `(organization_id, id)` stop a movement or balance from pointing at another organization's warehouse or item.

Procurement (migration 0015). `purchase_requests` (numbered per organization; status draft → submitted → approved | rejected, approved → ordered, open ones can be cancelled) with `purchase_request_lines` (one per stock item, quantity > 0). `quote_requests` (one per supplier per request; requested, received with currency and response time, or declined) with `quote_lines` (unit price per request line, checked by trigger to belong to the same request). `purchase_orders` (numbered per organization, one per quote at most, optional idempotency key; draft → issued → partially_received → received, or cancelled, or closed short) with `purchase_order_lines` (`received_quantity` between 0 and the ordered quantity). Triggers allow only the listed status changes, refuse line changes unless the parent is a draft, and refuse direct writes to `received_quantity`. `stock_movements.purchase_order_line_id` links a receipt to its order line; an insert trigger checks the item and that the order is open, a reversal inherits the link, and an after-insert trigger adds the movement's quantity to the line and recomputes the order status, so received quantities always equal the ledger. Composite `(organization_id, id)` foreign keys keep every row inside one organization.

Billing (migration 0013). `plans` (code, price per month or year, currency, trial days, limits where NULL means unlimited, one default; price, currency, interval and limits frozen once active; retired, never deleted). `subscriptions` (at most one current — trialing, active or past_due — and at most one open checkout per organization; period, cancel at period end, provider reference; ended rows are frozen). `payment_events` (every webhook, unique per provider and event id, payload and its SHA-256, processing outcome recorded once). `payments` (unique per provider payment id; amount fixed once captured; refunds are separate rows). `platform_admins` from the initial schema decides who runs billing.

BOMs (migrations 0011 and 0012). `bom_headers` are numbered per revision (`bom_number`), at most one `draft` per revision (partial unique index `uq_bom_one_draft`), and record the currency, optional price region, the string check run used and the frozen `totals`. `bom_lines` store the product, the exact `spec_version_id`, quantity (> 0), unit (`nos`, `set`, `m`, `kg`, `lot`), `origin` (`derived` or `manual`), `provenance` (roof layout or string check run) and the price choice: a supplier offer, or a typed price with currency and reference. Tax rate (0–100 %) and exchange rate (with its source) are stored per line and never defaulted. Release writes one `bom_price_snapshots` row per line (unit price, currency, tax inputs, exchange rate, source and validity as of release). Triggers keep released headers frozen (only `released → superseded` is allowed), released lines immutable and snapshots append-only. `documents` (0012) is append-only: one row per generated file (kind, status, private object key, size, SHA-256, branding copy); once ready or failed it cannot change, and rows cannot be deleted. `organization_branding` gains `logo_file_id`.

## Required integrity rules
- Unique `(manufacturer_id, normalized_mpn)` where MPN exists.
- Unique SKU within its defined owner scope.
- One current approved specification version per product at a time (enforce via application transaction and/or partial unique index).
- Offer validity intervals must be coherent.
- Price must be non-negative; currency must be valid.
- Released project revision references exact approved product spec versions.
- BOM quantity >= 0 and unit is explicit.
- Stock movements must balance and be immutable after posting; corrections use reversal entries.
- Tenant-owned foreign keys must not permit cross-tenant references.

## Data lifecycle
Draft -> validated -> submitted for review -> approved -> published -> retired.
A failed import never partially overwrites approved data. Use staging tables and a transaction for publish. Record source file checksum, importer version, operator, timestamps and row-level validation errors.
Migration 0006 adds `catalogue_import_jobs` (one per uploaded file; status previewed, failed, published, cancelled or expired; SHA-256, importer version, row counts, who published and when) and `catalogue_import_rows` (the cells as written, the validated data, errors, duplicate links and the created product). Publishing creates draft products only. It also adds the `expired` status for stored files whose upload was never completed.

## Retention and privacy
Define retention by jurisdiction and contract. Minimize personal data, support export/deletion workflows where legally required, and retain legally required financial/audit records. Document retention policy before launch.
