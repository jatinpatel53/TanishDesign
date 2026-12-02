# Product Requirements Document (PRD)

## 1. Product vision
Tanish Solar Design Cloud is a multi-tenant web platform for solar installers, EPCs, distributors and design teams to create solar projects, validate designs, generate bills of materials and commercial proposals, and source materials from TSD inventory or external suppliers.

## 2. Users and roles
- Platform Owner (Tanish Solar Design): one designated account manages tenants, global catalogue governance, plans, platform settings, TSD inventory access and support access under audited controls.
- Tenant Owner/Admin: manages company profile, users, roles, branding and subscription.
- Designer/Engineer: creates projects, layouts, runs engineering checks and releases design revisions where permitted.
- Sales User: manages customers, proposals and commercial pricing.
- Procurement User: compares supplier offers, creates purchase requests/orders.
- Warehouse User: manages TSD/tenant inventory where enabled.
- Viewer/Customer: views shared proposals and approved documents.
- Catalogue Editor/Approver: creates and verifies product records; approval must be separate from routine editing for controlled records.

## 3. Core capabilities
### 3.1 Identity, tenancy and white-label
- Organization-based tenancy; users may belong to multiple organizations.
- Roles and permissions enforced server-side.
- Tenant branding: logo, company name, colors, contact details and PDF theme.
- Tenant context resolved from authenticated membership, never trusted from arbitrary client input.
- Platform operator access is restricted, justified and audit logged.

### 3.2 Product information management (PIM)
- Categories: PV modules, inverters, batteries, charge controllers, cables, protection, mounting, earthing, connectors, meters, monitoring and communications.
- Manufacturer, model, SKU/MPN, GTIN where available, country of origin, status and lifecycle.
- Typed technical specifications with units, source references, datasheet attachments and verification status.
- Versioned specifications with effective dates and approval workflow.
- Regional supplier offers are separate from technical product master: supplier, region, currency, price, MOQ, lead time, stock status, validity and source.
- TSD inventory is separate from supplier offers.
- Compatibility rules are explicit, versioned and explainable.
- Import/export via CSV/XLSX. Google Sheets may be an optional import source only; never the source of truth.
- Duplicate detection by manufacturer + MPN and normalized identifiers.
- Unknown values remain NULL/unknown, not zero or fabricated.

### 3.3 Customer, site and project
- Customer CRM-lite records, contacts and addresses.
- Site coordinates/address, timezone, country, utility/grid context and design assumptions.
- Project types: grid-tied, hybrid, off-grid.
- Project revisions immutable after release; edits create a new revision.
- Autosave drafts, revision comparison and audit trail.

### 3.4 Design studio
- 2D canvas for roof planes, dimensions, obstacles, setbacks, module placement and orientation.
- Geometry in a defined coordinate reference/local project coordinate system with unit metadata.
- Module layout respects roof boundaries, setbacks, obstacles, spacing and orientation.
- 3D visualization is a presentation/geometry layer; engineering source geometry remains explicit and testable.
- Save editor state as versioned structured data, not screenshots.
- Export preview and drawing sheets.

### 3.5 Engineering engine
- Separate deterministic library/service from web routes and UI.
- Unit-aware inputs and outputs; explicit assumptions and source standard/version.
- PV string sizing: cold-weather maximum Voc, hot-weather operating voltage where supported, inverter MPPT window, maximum input voltage/current, parallel string constraints.
- Inverter selection and compatibility.
- Battery sizing and charge/discharge checks for hybrid/off-grid phases.
- Cable sizing, voltage drop, protection, earthing and other calculations only when the governing method and required inputs are defined and approved.
- Each run records engine version, ruleset/standard version, inputs, outputs, warnings and trace.
- No AI-generated engineering result can be auto-approved. AI may explain or assist data entry but deterministic engine and qualified approval govern.

### 3.6 BOM and commercial documents
- BOM lines reference product and specification version.
- Quantity formulas and engineering provenance are stored.
- Price snapshots capture supplier/TSD source, currency, tax, validity and timestamp.
- PDF proposal, technical summary, BOM PDF/XLSX and SLD/drawing exports.
- Released documents are immutable artifacts; regenerate as a new revision.

### 3.7 Procurement and inventory (later MVP+)
- Supplier comparison and quote requests.
- Purchase orders and receipts.
- Warehouse and stock movements with immutable transaction history.
- Reservation/availability rules; never treat a supplier offer as TSD stock.

### 3.8 Subscription and billing
- Plans, feature entitlements, seat/project/storage limits.
- Payment provider integration behind an adapter.
- Webhook signature verification, idempotency and reconciliation.
- Billing country, tax and currency rules configurable by jurisdiction.

## 4. Non-functional requirements
- Security: OWASP-aligned, tenant isolation, least privilege, encrypted transport, secrets manager.
- Reliability: managed PostgreSQL, automated backups, restore drills, health checks.
- Performance: pagination, indexing, async jobs for heavy work, caching only where safe.
- Accessibility: keyboard support and clear validation.
- Internationalization: locale, timezone, units, currency, country-specific standards.
- Observability: structured logs, metrics, tracing, audit events and alerting.
- Maintainability: modular monolith initially, documented APIs, migrations and automated tests.

## 5. MVP acceptance criteria
1. A tenant can register, invite users and assign roles.
2. Tenant branding appears in application and generated proposal.
3. Catalogue editor can create/import products; approval publishes a version.
4. Unapproved/invalid products cannot be selected in released designs.
5. A user can create a customer, site and grid-tied project.
6. User can draw supported roof surfaces and place supported PV modules.
7. Engineering run produces deterministic outputs and traceable warnings for supported inverter/module combinations.
8. BOM references exact product/specification versions and calculates quantities.
9. Proposal and BOM exports include project revision, assumptions and source product versions.
10. Tenant A cannot read or mutate Tenant B data; automated tests prove this.
11. Audit events record security-sensitive and release actions.
12. Backup restoration and deployment rollback have been tested.

## 6. Explicit exclusions for initial MVP
- Automated legal/code certification.
- Unbounded support for every country's electrical standards.
- Fully autonomous AI engineering approval.
- Detailed CFD, structural engineering certification or guaranteed shading/yield simulation.
- ~~Marketplace escrow/payment settlement.~~ Now in scope: supplier marketplace with platform-collected payments (ADR-0004).
- Live inverter monitoring.
