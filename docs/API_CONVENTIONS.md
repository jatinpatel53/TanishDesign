# API and Integration Conventions

- Prefix: `/api/v1`.
- JSON request/response; Pydantic validation at boundaries.
- UUID identifiers and UTC ISO-8601 timestamps.
- Error structure: `code`, `message`, optional `details`, `request_id`.
- List endpoints support `limit`, `cursor` (or documented page pagination), filters and stable sort.
- Never accept `organization_id` as authority from request body; resolve from authenticated membership and explicit active organization context.
- Use idempotency keys for imports, payment events, stock posting and purchase-order creation.
- File uploads use a two-step authorized upload flow: the API issues a short-lived V4 signed URL for a private Cloud Storage object, the browser uploads directly, then the API confirms, checks size/MIME/checksum and records metadata.
- Health: `GET /healthz` (liveness, no dependencies) and `GET /readyz` (checks database). Internal task endpoints live under `/internal/` and are not exposed through the public API docs.
- API changes are documented in OpenAPI and tested for backward compatibility.
- External integrations use adapters and webhook signature validation.
