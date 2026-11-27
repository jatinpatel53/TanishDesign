# Claude Code Prompt 02 — Product Information Management

Implement Phase 2 only.

Build catalogue domain:
- Product categories, manufacturers, products and normalized identifiers.
- Typed specification definitions and versioned product specifications.
- Draft -> review -> approved -> retired workflow.
- Approval permissions and audit events.
- Datasheet/image metadata with a `BlobStore` adapter over private Cloud Storage (V4 signed upload/download URLs, `fake-gcs-server` locally).
- Suppliers and regional supplier offers with currency, region, validity, MOQ and lead time.
- JNM inventory model kept separate from supplier offers.
- Catalogue admin UI: list, filter, product detail, edit, spec version history and approval queue.
- CSV/XLSX import staging, preview, row-level validation, duplicate detection and atomic publish.
- Export with CSV formula-injection protection.

Critical:
- Unknown remains NULL.
- Invalid import cannot partially overwrite live approved records.
- Product spec update creates a new version; never mutate approved version.
- Technical data needs source reference and approval.
- Supplier prices never overwrite technical specifications.
- Google Sheets is optional and must not be a runtime dependency.

Add tests for permissions, import idempotency, rollback, version immutability, tenant boundaries and duplicate handling. Stop at Gate B.
