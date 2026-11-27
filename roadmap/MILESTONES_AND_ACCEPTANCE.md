# Milestones, Definition of Done and Acceptance Gates

## Universal Definition of Done
A feature is done only when:
- Requirements and edge cases are documented.
- Authorization and tenant isolation are implemented and tested.
- Validation and error states are present.
- Unit/integration tests pass; critical paths have regression tests.
- API/schema changes have migrations and rollback notes.
- Logs/audit events exist where appropriate.
- User-facing help or operator notes are updated.
- No secrets or personal data are logged.
- CI passes and code is reviewed.

## Gate A — Foundation
- Fresh clone starts with documented commands.
- Empty database migrates to head.
- Health/readiness endpoints distinguish API and DB status (`/healthz`, `/readyz`); task dispatcher configured.
- API and web images build and start with `PORT` set, as Cloud Run runs them.
- Authenticated user can only access organizations where membership exists.
- Tenant-isolation test matrix passes.

## Gate B — Catalogue
- Create/edit product draft.
- Validate typed technical fields and units.
- Upload datasheet privately.
- Submit for approval; approver publishes version.
- Import preview shows row errors without writing live data.
- Publish is atomic and idempotent.
- Old approved versions remain retrievable.

## Gate C — Design
- Supported roof surfaces and obstacles persist.
- Module count and geometry reproduce from saved revision.
- Invalid geometry is blocked or visibly flagged.
- Undo/redo and autosave work under network interruption tests.

## Gate D — Engineering
- Every result identifies engine/ruleset versions.
- Golden vectors reviewed by qualified engineer.
- Missing critical inputs return incomplete, not pass.
- Boundary and regression tests pass.
- Findings are understandable and actionable.

## Gate E — BOM and documents
- BOM line includes source product/spec version and quantity provenance.
- Price snapshot preserves currency, tax, source and timestamp.
- Released document is immutable.
- PDF and XLSX exports match database records.

## Gate F — Production
- Security checklist completed.
- Load and performance targets defined and tested.
- Backup restoration and rollback rehearsal completed.
- Monitoring and alerting verified.
- Support escalation and incident process available.
