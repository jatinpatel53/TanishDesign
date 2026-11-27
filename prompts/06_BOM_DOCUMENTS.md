# Claude Code Prompt 06 — BOM, Pricing Snapshots and Documents

Implement Phase 6:
- Generate BOM from a project revision and engineering result.
- BOM line stores product ID, exact approved spec version, quantity, unit and derivation provenance.
- Source pricing from JNM inventory or regional supplier offer; show alternatives and source timestamps.
- Snapshot unit price, currency, tax inputs and converted totals at release.
- Generate branded proposal PDF and BOM PDF/XLSX in the `tsdc-export` Cloud Run Job (or a Cloud Tasks handler for small files); store outputs in private Cloud Storage and serve via signed URLs.
- Released BOM/documents are immutable; edits create new revision.
- Validate that every BOM product is approved and compatible for the project context.

Add tests proving later catalogue or price changes do not alter released BOM/documents. Stop at Gate E.
