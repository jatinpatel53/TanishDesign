# Catalogue import templates

These CSV files are import examples, not a substitute for the production schema.
- Keep numeric fields numeric and use column names to communicate units.
- Use ISO country/currency codes in the full import schema.
- Blank means unknown; do not fill missing specifications with zero.
- Example rows are explicitly fictitious and must never be published as real products.
- Production importer must validate against category-specific schema, stage rows, show errors, and require approval before publishing.
- Prefer datasheet URL plus a stored copy/checksum in object storage; do not trust arbitrary remote URLs without SSRF protections.
- Imports never set approval state, and `verification_status` may only be `unverified` on import. `approval_status` and `specification_version` are not import columns: every imported row lands as a draft, and approval happens in the app by a different user than the one who imported it.
- `almm_listed` (India): leave blank unless confirmed against the current official ALMM list; record the list reference in `source_reference`.
