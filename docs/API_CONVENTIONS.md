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

## Authentication (Phase 1.2)
- `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`.
- Server-side sessions: the `tsdc_session` cookie (HttpOnly, SameSite=Lax, Secure in hosted envs) holds a random
  token; the database stores only its SHA-256. Absolute lifetime 7 days, idle timeout 24 hours.
- CSRF: every authenticated non-GET request must send `X-CSRF-Token` equal to the `tsdc_csrf` cookie
  (an HMAC of the session token). Missing or wrong token returns 403 `csrf_failed`.
- Passwords: Argon2id, 12–128 characters. Login failures are recorded in `login_attempts`; 5 failures per email or
  50 per IP within 15 minutes return 429 `too_many_attempts`. Wrong password and unknown email return the same 401.
- The browser always calls the API through the web app's same-origin `/api/*` proxy, because Cloud Run's
  `*.run.app` hosts are different sites and would block the session cookie. A load balancer with path routing
  can replace the proxy once a custom domain exists.
