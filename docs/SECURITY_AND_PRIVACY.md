# Security, Privacy and Tenant Isolation

## Minimum controls before pilot
- TLS everywhere; secure cookies; CSRF protection where applicable.
- Password hashing using a modern password hash; MFA for platform admins and tenant admins.
- Server-side authorization on every endpoint and object access.
- Tenant context from authenticated membership only.
- Automated cross-tenant isolation tests.
- Secrets in Google Secret Manager, injected into Cloud Run at deploy; never committed or embedded in frontend.
- Parameterized SQL/ORM; input validation; output encoding.
- Upload allowlists, size limits, MIME verification, malware scanning and private object storage.
- Rate limits for login, password reset, imports, exports and expensive calculations.
- Audit events for user/role changes, catalogue approvals, engineering release, BOM release, pricing and billing.
- Dependency and container image scanning.
- Secure headers, CSP, least-privilege service accounts and network restrictions:
  - one service account per Cloud Run service/job (`tsdc-api`, `tsdc-web`, `tsdc-jobs`), no default compute SA;
  - Cloud SQL on private IP only, reached via the Cloud SQL connector; no public IP in staging/production;
  - buckets with public access prevention; the API signs URLs, browsers never get bucket credentials;
  - internal task endpoints accept only OIDC tokens from the Cloud Tasks service account;
  - CI deploys through Workload Identity Federation, never a downloaded JSON key.
- Backups encrypted and restore-tested.

## Privacy
- Data inventory and purpose for each personal data field.
- Consent/notice and retention schedule appropriate to each market.
- User export and deletion workflow subject to legal retention obligations.
- Data-processing agreements and subprocessors register.
- Avoid collecting sensitive personal data unless necessary.
- Do not place customer personal data or secrets in catalogue imports.

## Threat model to test
- Tenant ID tampering / insecure direct object references.
- Privilege escalation and role confusion.
- Cross-tenant file URL access.
- CSV formula injection on exports.
- Malicious/oversized file upload (including direct-to-GCS uploads that bypass API size checks: use signed URL `x-goog-content-length-range`).
- SSRF through user-provided datasheet URLs.
- Replay/forged payment webhooks.
- Import poisoning and duplicate products.
- Dependency compromise and leaked secrets.
- Background job running under wrong tenant context.
