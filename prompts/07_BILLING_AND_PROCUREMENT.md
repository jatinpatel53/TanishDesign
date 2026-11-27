# Claude Code Prompt 07 — Billing, Entitlements and Procurement Foundation

Implement Phase 7 in bounded scope:
- Plans, subscriptions, entitlements and usage limits.
- Payment provider adapter interface; do not hardcode one provider into domain logic.
- Verify webhook signatures, idempotency and event replay protection.
- Tenant billing page and platform admin controls.
- Basic supplier quote request and purchase request only if MVP schedule permits.
- Inventory transactions use append-only stock movements and transactional balance updates.

Test entitlement enforcement server-side, duplicate webhook handling, payment reconciliation and inventory invariants. Stop at Phase 7 gate.
