# Open Decisions Register

The product owner and domain reviewers must resolve these before the affected phase:
1. Initial launch country and applicable grid/electrical standards and editions.
2. First supported roof geometry types and unit conventions.
3. Exact MVP product categories and mandatory technical fields.
4. Which payment provider and email provider. **Payment provider: Razorpay, chosen by the owner on 1 Dec 2026** (Subscriptions API, adapter in `app/billing/razorpay.py`; the owner enters the keys). The built-in test provider stays for local work and is refused in production. Razorpay goes live at launch (owner, 1 Dec 2026). **Hosting: self-hosted on the owner's PC behind a Cloudflare Tunnel (ADR-0003, 1 Dec 2026); Google Cloud asia-south1 (ADR-0001) remains the upgrade path.**
5. Data residency and privacy requirements for target markets. **India data is hosted in asia-south1 (ADR-0001); international markets still open.**
6. Pricing/tax calculation policy and currency conversion source.
7. Engineering reviewer(s) and approval authority.
8. Expected tenant count, product catalogue size, concurrent users and file storage.
9. RPO/RTO, uptime target and support hours. (Decides when Cloud SQL regional HA is switched on; it is off at first.)
10. Whether JNM stock is visible to all tenants or only selected commercial partners. **Decided by the owner on 1 Dec 2026: only the companies the owner allows.** A platform owner names JNM's company and grants or revokes access per company (`/app/platform` → JNM stock); JNM chooses which items are shared and at what partner price. Granted companies can price BOM lines from it. Stock reservations are still later.

Do not silently choose safety-critical or legally material defaults. Record each decision in an ADR with owner, date, options, decision and consequences.
