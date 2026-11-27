# Claude Code Prompt 08 — Security, QA, Deployment and Release

Implement Phase 8:
- Review threat model and authorization matrix.
- Tenant isolation test sweep across all endpoints, files, exports, jobs and documents.
- Rate limiting, secure headers, upload validation, secret scanning and dependency/container scanning.
- Structured logs, metrics, error reporting and alerts.
- Staging deployment to Cloud Run (asia-south1) and smoke tests; external HTTPS load balancer + Cloud Armor; Cloud Monitoring uptime checks and alert policies.
- Decide and, if approved, enable Cloud SQL regional HA for production.
- Load tests with documented targets and measured results.
- Cloud SQL automated backup + PITR plus a successful restore drill into a new instance.
- Rollback rehearsal and release runbook.
- Pilot UAT checklist and known-issues register.

Do not call the product production-ready unless every production checklist item is complete or formally risk-accepted. Stop at Gate F.
