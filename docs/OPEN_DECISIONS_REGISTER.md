# Open Decisions Register

The product owner and domain reviewers must resolve these before the affected phase:
1. Initial launch country and applicable grid/electrical standards and editions.
2. First supported roof geometry types and unit conventions.
3. Exact MVP product categories and mandatory technical fields.
4. Which payment provider and email provider. **Payment provider: deferred by the owner on 30 Nov 2026; billing runs on the built-in test provider behind a provider-neutral adapter until one is chosen.** **Cloud provider decided: Google Cloud, asia-south1 (ADR-0001).**
5. Data residency and privacy requirements for target markets. **India data is hosted in asia-south1 (ADR-0001); international markets still open.**
6. Pricing/tax calculation policy and currency conversion source.
7. Engineering reviewer(s) and approval authority.
8. Expected tenant count, product catalogue size, concurrent users and file storage.
9. RPO/RTO, uptime target and support hours. (Decides when Cloud SQL regional HA is switched on; it is off at first.)
10. Whether JNM stock is visible to all tenants or only selected commercial partners. (Phase 7 built inventory per company; using stock as a BOM price source waits for this decision.)

Do not silently choose safety-critical or legally material defaults. Record each decision in an ADR with owner, date, options, decision and consequences.
