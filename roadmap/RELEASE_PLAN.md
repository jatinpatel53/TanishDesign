# Release Strategy

## Environments
- Local: developer machines using Docker Compose.
- Development: GCP project `tsdc-dev` (Cloud Run + Cloud SQL, asia-south1); synthetic data only.
- Staging: GCP project `tsdc-staging`, production-like configuration and anonymized/test data.
- Production: GCP project `tsdc-prod`, managed services, restricted access, monitored deployment.

## Release flow
1. Feature branch and pull request.
2. Automated lint/type/test/security checks.
3. Database migration review and migration test.
4. Deploy to development; run smoke tests.
5. Promote same immutable image/artifact to staging.
6. UAT and engineering review for calculation changes.
7. Backup/snapshot before risky migration.
8. Deploy production as a new Cloud Run revision with `--no-traffic`, verify on its tagged URL, then shift traffic (gradually if needed).
9. Run smoke tests and monitor error/latency metrics.
10. Roll back by shifting traffic to the previous Cloud Run revision, or execute a documented forward-fix; database rollback only when safe.

## Versioning
- Semantic versioning for public API where appropriate.
- Separate `engineering_engine_version` and `ruleset_version`.
- Catalogue specification versions are immutable.
- Released project revision and generated document versions are immutable.

## Change control
Any change to engineering equations, supported standards, catalogue mandatory fields, pricing/tax behavior, tenant security or data retention requires documented impact analysis and reviewer approval.
