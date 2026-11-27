# Backup and Disaster Recovery (Google Cloud)

- Cloud SQL automated daily backups (encrypted by Google; keep 7 in dev, 30 in production) and
  point-in-time recovery (write-ahead log retention 7 days) enabled from staging onward.
- Cloud SQL deletion protection on staging and production instances.
- Cloud Storage object versioning on file buckets, with lifecycle rules to delete non-current versions after
  90 days. Soft delete (default 7 days) left on.
- Optional later: cross-region backup copies to `asia-south2` (Delhi) and a dual-region bucket.
- Define RPO and RTO with the business owner before production (Open Decision #9). Regional HA for Cloud SQL is
  off at first and is switched on before production if the RTO needs it.
- At minimum, test a full restore before pilot and on a recurring schedule: restore the latest backup or a PITR
  clone into a new Cloud SQL instance, point a staging API revision at it, run smoke tests.
- Keep backup administration (`roles/cloudsql.admin`) on people, not on application service accounts.
- Restoration sequence: Cloud SQL instance, Cloud Storage objects, Secret Manager versions/config, Cloud Run
  revisions (by image digest), DNS/load balancer.
- Verify referential integrity and that file metadata rows resolve to existing objects after restore.
- Record restore drill date, duration, outcome and corrective actions.
- Never claim a backup is valid until restoration has been tested.
