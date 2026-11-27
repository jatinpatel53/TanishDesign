# Production Launch Checklist

## Product and engineering
- [ ] MVP scope and supported jurisdictions published.
- [ ] Engineering methods/ruleset reviewed by qualified engineer.
- [ ] Golden calculation tests pass.
- [ ] Product data approval and provenance operational.
- [ ] Unresolved critical findings block release.

## Security and privacy
- [ ] Tenant isolation tests pass.
- [ ] Admin MFA and least privilege enabled.
- [ ] Secret Manager configured; no service-account keys exist; runtime SAs are least-privilege.
- [ ] Cloud SQL private IP only, deletion protection on, backups + PITR on; HA decision recorded.
- [ ] Buckets have public access prevention and versioning.
- [ ] External HTTPS load balancer + Cloud Armor in front of Cloud Run; custom domain and certificates live.
- [ ] Upload and webhook security tested.
- [ ] Privacy notice, terms, retention and support process reviewed.

## Operations
- [ ] Staging UAT signed off.
- [ ] Load/performance test completed.
- [ ] Backups and restore drill passed.
- [ ] Cloud Monitoring uptime checks, alert policies (5xx rate, latency, Cloud SQL CPU/connections/storage) and incident contact list configured.
- [ ] Billing budget and alerts set on the production project.
- [ ] Rollback rehearsed.
- [ ] Support and onboarding materials ready.

## Commercial
- [ ] Plans and entitlements tested.
- [ ] Payment provider and webhook reconciliation tested, if enabled.
- [ ] Tax/currency behavior reviewed for launch jurisdiction.
- [ ] Customer support and service-level statements approved.
