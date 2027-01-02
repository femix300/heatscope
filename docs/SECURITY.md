# Security

Practical v1 baseline. The threat model is a public portfolio application with user
accounts, user-owned geospatial data, background jobs, and API keys: the realistic
risks are credential attacks, broken ownership checks, abusive or malformed input
exhausting the worker, secret leakage, and dependency vulnerabilities. Controls here
are sized to those risks. Simple role enum (`user`, `admin`); no external identity
provider and no elaborate RBAC until a real requirement shows up. This document only
promises what v1 implements; anything deferred is named as deferred.

## Authentication flows

### Registration

- `POST /api/v1/auth/register` with email and password. Email is normalised
  (trimmed, lowercased) before storage and uniqueness checks.
- Password rules: minimum 12 characters, maximum 128 characters, no composition
  rules (no forced symbols or mixed case; length is the control). The minimum is
  fixed at 12 in config (`PASSWORD_MIN_LENGTH` accepts no other value) and the
  schema and service read the same constant, so the layers cannot disagree.
  Passwords are NFKC-normalised before hashing, verification, and denylist
  checks, so visually identical spellings cannot bypass the denylist or lock a
  user out; hashes created before normalisation existed for passwords with
  compatibility characters would not verify afterwards, which is acceptable
  pre-launch and would need a reset flow after launch. The password is never
  logged, echoed, or stored in any form other than its hash.
- The denylist is a vendored corpus of the 10,001 most common passwords
  (SecLists `Passwords/Common-Credentials/10k-most-common.txt`, MIT licence,
  vendored at `backend/app/core/common_passwords.txt` with its source header;
  never fetched at runtime). A candidate is rejected when any normalised
  variant matches the corpus: case-folded, stripped of trailing digits and
  punctuation, and leet-decoded (`p@ssw0rd12345` and `Password12345!` both
  match `password`). Passwords containing the email local-part, a display-name
  part (four characters or longer, so short names do not false-positive), or
  "heatscope" are also rejected, including with separators between letters.
- Duplicate email returns 409 with a generic message. Registration responses do not
  confirm whether an email is already registered beyond what the flow requires.
- Passwords are hashed with Argon2id. Parameters are pinned in code
  (time cost 3, memory 65,536 KiB, parallelism 4, 32-byte hash, 16-byte salt),
  not in deployment config, and stored encoded in the hash so they can be
  raised later and rehashed transparently on next login. Hashing and
  verification run in worker threads off the event loop, at most four at a
  time per worker, without holding a database connection; attempts beyond
  that bound are shed immediately with 429 and `Retry-After` instead of
  queueing, so a login flood cannot stall the worker or build an unbounded
  backlog of memory-hard hashes.

### Login

- `POST /api/v1/auth/login`. Unknown email and wrong password return the identical
  generic 401 error, and the response time does not meaningfully differ between the
  two cases (a dummy hash verification runs when the user does not exist).
- On success the response body carries a short-lived JWT access token, and a refresh
  token is set as a cookie (flags below). Token responses carry
  `Cache-Control: no-store`. The access token is kept in memory in the
  Angular app only; it is never written to localStorage or sessionStorage.
- Access token lifetime: 15 minutes, and config cannot lengthen it (the
  setting's ceiling is the canonical 15 minutes; refresh likewise caps at
  7 days). Claims are minimal: subject (user ID), role, issued-at, expiry,
  issuer, audience. No email, no PII, no permissions list that can go stale.
  The role claim is validated against the known roles (`user`, `admin`) when a
  token is decoded, but it is never trusted for authorization: the current
  user is reloaded from the database on every protected request, so a stale
  or forged role in an otherwise valid token grants nothing.
- Login attempts are rate limited per account and per IP (see rate limits).
  Every login failure (unknown email, inactive account, wrong password) is
  logged as a `login_failed` security event with the reason, the client IP
  identity, and the SHA-256 hash of the normalised email, without the raw
  email or the attempted password; the response stays generic either way.

### Refresh and rotation

- `POST /api/v1/auth/refresh` reads the refresh cookie, validates it against the
  stored session record, and issues a new access token plus a new refresh token.
  Refresh tokens are opaque random values; only their hashes are stored server-side.
- Rotation is mandatory: each refresh token is single-use. Presenting an
  already-rotated token is treated as theft: the entire session family for that
  login is revoked and the event is audit-logged. Consumption is a conditional
  update, and refresh, logout and reuse-revocation serialise on a
  transaction-scoped advisory lock keyed by the session family, so concurrent
  refreshes with one cookie succeed at most once and a refresh racing logout
  cannot resurrect the session. Re-presenting a rotated token after logout or
  expiry is rejected without a theft event, since the family is already dead.
- Refresh token lifetime: 7 days, absolute from login, not sliding indefinitely.
  A new login is required after that.
- Refresh cookie flags: `HttpOnly`, `Secure` in production, `SameSite=Lax`, path
  restricted to `/api/v1/auth`, so the cookie is not sent on ordinary API calls.
- The Angular client serialises refresh, login, and logout across tabs with the
  Web Locks API where available, so ordinary multi-tab use does not present a
  rotated token and trip theft detection. Backend reuse detection is not
  weakened with a grace window. Browsers without Web Locks retain the residual
  cross-tab race. Cross-tab login/logout notifications never carry tokens.

### Logout and session end

- `POST /api/v1/auth/logout` revokes the refresh session server-side and clears the
  cookie. Access tokens are short-lived and expire naturally; there is no access
  token denylist in v1, which is why the lifetime is 15 minutes. If the logout
  request fails transiently, the frontend keeps the local session and tells the
  user they are still signed in rather than pretending the server session ended.
- Password change revokes all refresh sessions for the user.
- Deferred: expired and revoked session rows are not yet cleaned up, and there
  is no cap on concurrent session families per user. Rows accumulate until a
  cleanup job and a cap land; expiry and revocation still reject them.
- Tokens are never logged and never placed in URLs, including in error messages and
  redirects.

### Token verification

- Every protected request verifies JWT signature, issuer, audience, and expiry
  server-side. The algorithm is pinned to HS256 in the settings type, not just
  by default. The signing secret comes from validated config: at least 32
  characters, at least 16 distinct characters, and enough per-character
  entropy that a repeated or typed secret is rejected at startup, with
  placeholder values rejected outright in production. It is rotatable through
  config without a code change.
- Client-supplied user IDs and roles in bodies, query strings, or headers are never
  trusted. Identity comes from the verified token or API key, nowhere else.

## Authorization and ownership

- Default deny: a route is protected unless explicitly public. Public routes in v1
  are registration, login, refresh, and the operational health endpoints. Adding a
  public route requires justification in the PR.
- Two layers, both required: router-level role gates (admin endpoints reject regular
  users with 403) and service-level ownership checks on every user-owned resource.
  Ownership is enforced in repository queries (`get_by_id_for_owner`), so another
  user's resource is indistinguishable from a missing one and returns 404 rather
  than confirming existence.
- Hiding a button or route in the frontend is never a security control. The API
  enforces everything regardless of what the UI shows.

Ownership matrix approach: every resource type has an explicit row in the table
below, maintained as features are added. A new resource type without a row is a
review failure.

| Resource | Owner can | Other user | Admin |
| --- | --- | --- | --- |
| Areas | Create, read, update, delete own | 404 | Read for support, no silent edits |
| Analyses | Create, read own (no retry or delete endpoint) | 404 | Read for support |
| Monitoring rules | Create, read, update, delete own | 404 | Read for support |
| Alerts | Read own, mark read | 404 | Read for support |
| API keys | Create, list, revoke own | 404 | Revoke if abused, audit-logged |
| User account | Read and update own profile | 403 | Manage roles, audit-logged |

The Admin column is deferred: no admin endpoints or role gates exist yet, so
admins currently get no read access to other users' resources through the API.
It lands with the first admin endpoint, audit-logged as the matrix states.

Child creation checks the parent: a monitoring rule can only reference an area the
caller owns, an analysis only the caller's area. Background workers load the
analysis by ID from the stored row (the one non-owner-scoped read, since a task
payload carries only the analysis ID and no user identity) and take the owner
and area from that row, never from the payload. Deleting an area cascades to
its analyses and their cells, erasing them; there is no analysis delete
endpoint of its own.

## API keys

- Keys are created in the UI or API, shown raw exactly once at creation, and stored
  only as a SHA-256 hash. List responses show name, prefix, expiry, created and
  last-used timestamps, and revoked/active state, never the raw key or its hash.
- Key format is `hs_live_<prefix>_<secret>`: the recognisable marker lets secret
  scanners flag a leaked key, the prefix is the public lookup segment shown in
  listings, and the secret carries 32 bytes of randomness.
- Keys are read-only in v1: they authenticate as their owner only on the analysis
  read endpoints and the analysis export. Writes and key management always need a
  bearer token, and a request carrying both credentials is a 400. There are no
  per-key scopes yet; read-only is the scope.
- Keys can be revoked immediately by the owner; revocation takes effect on the next
  request and revoking twice is the same 200. Optional expiry (1 to 365 days) is
  supported and encouraged in the UI copy. At most
  `API_KEYS_MAX_ACTIVE_PER_USER` active keys per user (10 by default, 1 to 50),
  enforced at creation under a per-owner advisory lock with a 409
  `LIMIT_EXCEEDED`; expired and revoked keys do not count.
- Last-used timestamps are recorded (at most once a minute per key) so stale keys
  are visible. Keys are never accepted in query strings; header only. Key traffic
  currently counts in the general unauthenticated per-IP rate-limit bucket; a
  dedicated per-key bucket is deferred (see below).

## Input validation limits

All inputs are Pydantic-validated at the boundary, and limits below are enforced in
config so they can be tuned without code changes. Exceeding a limit is a 400 with
field-level details, never a 500 and never silent truncation.

| Input | Limit | Reason |
| --- | --- | --- |
| JSON request body | 1 MB | Polygon payloads are the largest legitimate bodies |
| Polygon vertices | 1,000 total across all rings | Bounds geometry processing cost |
| Polygon area | 2,500 km2 | Keeps grid generation and provider calls bounded |
| Analysis date range | 92 days | Bounds provider data volume per job |
| Grid resolution | 100 m to 1,000 m | Prevents cell-count explosion |
| Grid cells per analysis | 10,000 | Hard cap checked before enqueueing |
| Page size | Default 20, maximum 100 | Bounds list response cost |
| String fields (names) | 120 characters | Names are labels, not documents |
| Monitoring threshold | -20 to 60 degrees Celsius | Physically plausible range |
| Active monitoring rules per user | 20 (`MONITORING_MAX_ACTIVE_RULES_PER_USER`, 1 to 20) | Bounds scheduled provider work per account; enforced on create/activate under a per-owner advisory lock, returning 409 `LIMIT_EXCEEDED` |
| Active API keys per user | 10 (`API_KEYS_MAX_ACTIVE_PER_USER`, 1 to 50) | Bounds live credentials per account; enforced on create under a per-owner advisory lock, returning 409 `LIMIT_EXCEEDED`. Expired and revoked keys are uncapped |
| Concurrent queued or running analyses per user | 3 (`ANALYSIS_MAX_CONCURRENT_PER_USER`, 1 to 10) | Protects the worker from one account; enforced at submission under a per-owner advisory lock, returning 409 `LIMIT_EXCEEDED` |
| File upload (exports) | Dedicated endpoint, size and type limits | Uploads never use the JSON path |

Additional input rules:

- GeoJSON is validated with Shapely: geometry type, ring closure, self-intersection,
  coordinate ranges (longitude -180 to 180, latitude -90 to 90), non-zero area, and
  the vertex and area limits above. The geometry object may contain only `type` and
  `coordinates`; extra members, including a `crs` naming another projection, are
  rejected rather than read as EPSG:4326. Edges crossing the antimeridian (a
  longitude jump over 180 degrees) are rejected because a single stored Polygon
  cannot represent the split geometry. Invalid geometry returns `INVALID_GEOMETRY`.
- Sorting and filtering use whitelisted fields only. Raw client strings never reach
  SQL. All queries are parameterised through SQLAlchemy; string-built SQL is banned,
  including in migrations and scripts.
- Unknown fields in request bodies are rejected, so clients cannot smuggle
  server-controlled fields such as `owner_id`, `role`, or `status` into writes.
  Those fields are absent from request schemas entirely.
- Output is shaped by response schemas. Password hashes, token hashes, API key
  hashes, internal notes, and soft-delete markers never appear in responses.
- The body size limit counts bytes on the request stream, not just the
  `Content-Length` header, so chunked transfer encoding cannot bypass it.
  Oversized bodies return 413 `PAYLOAD_TOO_LARGE` before routing, CSRF, or
  rate-limit checks parse or count them.

## Rate limiting

Rate limits are enforced per IP for unauthenticated traffic and per user or API key
for authenticated traffic, returning 429 with the standard error envelope and a
`Retry-After` header. Starting values, tuned from observed traffic:

| Endpoint group | Limit |
| --- | --- |
| Login | 5 attempts per 15 minutes per account, 10 per minute per IP |
| Register | 10 per hour per IP |
| Refresh | 30 per hour per presented refresh token |
| Analysis submission | 20 per hour per user, on top of the general bucket |
| General authenticated API | 300 requests per minute per user |
| API key traffic | General unauthenticated per-IP bucket for now; a dedicated 120 requests per minute per key bucket is deferred |
| Unauthenticated API | 60 requests per minute per IP |

Login, register, and refresh are separate buckets, so abuse of one cannot lock
out the others from a shared NAT address. The per-account login bucket is keyed
by the SHA-256 hash of the normalised email, so Redis keys and logs hold no
email addresses. Refresh is keyed by the hash of the presented token, which
caps replay of one token; it also counts against the unauthenticated IP
bucket, because a fresh garbage cookie per request would otherwise mint a
fresh bucket each time. Logout counts against the unauthenticated IP bucket.
The general buckets cover everything else under the API prefix: a request with
a valid access token counts per user, anything else per IP. Operational
endpoints (`/healthz`, `/readyz`) are not limited. Responses on limited
endpoints carry `X-RateLimit-Limit` and `X-RateLimit-Remaining` for the most
specific bucket that applied, exposed to browser clients through CORS.

Client IP identity only honours `X-Forwarded-For` when `TRUSTED_PROXY_COUNT`
is set: the entry that many places from the end of the header is the first
address a trusted proxy observed, and anything before it is client-supplied
and ignored. A selected entry that is not a valid IP falls back to the peer
address. IPv6 identities are normalised to their /64, since one host commonly
controls the whole /64 and can rotate through it; IPv4 addresses are used
as-is.

The Redis limiter has socket connect and read timeouts
(`RATE_LIMIT_REDIS_TIMEOUT_SECONDS`, default 1 second) so a stalled Redis
cannot hang an auth request. If Redis is unreachable, limiting falls back to
an in-process fixed window rather than failing open (unlimited credential
stuffing) or closed (every login locked out); during an outage the effective
limit is the configured limit times the worker count, and counts reset to the
Redis values when it recovers.

The windows are fixed, not sliding, so a burst straddling a window boundary
can briefly reach twice the limit. That boundary burst is accepted for v1;
a sliding window is deferred until observed traffic justifies it.

Rate limiting is a cost and abuse control, not a substitute for authorization.
Limits live in config. Hitting a limit is logged with the bucket, identity
(hashed where the identity is an email or token), and endpoint, without
request bodies or secrets.

## CORS and security headers

- CORS allowlist contains only known frontend origins, configured per environment.
  Wildcard origins are never combined with credentials; in production there is no
  wildcard at all.
- CSRF: `POST /auth/login`, `/auth/register`, `/auth/refresh`, and
  `/auth/logout` validate the `Origin` header (falling back to `Referer`)
  against the CORS allowlist and reject an unlisted origin with 403
  `FORBIDDEN`, before rate limiting so a forged request cannot consume the
  victim's bucket. SameSite alone would leave a gap if
  `COOKIE_SAMESITE=none` were ever configured, and login CSRF needs no cookie
  at all. A request with neither header is allowed: browsers always send
  `Origin` on POST, so its absence means a non-browser client, which cannot
  be tricked into a forged request.
- Security headers are set by middleware on every response except an
  unhandled-exception 500, which is produced outside the middleware stack
  and currently carries no security, CORS, rate-limit, or request-id
  headers (the envelope still carries the request ID). Closing that gap is
  deferred; the headers below apply to every other response:
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, and `Strict-Transport-Security` in production
  behind HTTPS. A content security policy is set for the frontend host.
- The API is served over HTTPS in any deployed environment. Cookies marked `Secure`
  assume it; local development is the only HTTP exception.

## Secrets handling

- Secrets exist only in validated config loaded from the environment, and in the
  host or CI secret store. They are never committed, never in `.env.example` beyond
  placeholders, never in issues, PRs, logs, or chat.
- gitleaks runs in CI on every PR as the backstop. The primary control is not
  putting secrets in the repository in the first place.
- Any secret that is exposed, in any medium, is rotated immediately and the exposure
  is treated as compromise, not as a near miss.
- Distinct secrets per environment. Development secrets never work in production,
  and the test environment has its own throwaway values.
- Database and Redis are not exposed publicly in deployment; the API and worker
  reach them over the private network or Compose network.

## PII and logging redaction

Collect the minimum: email, display name, and the user's own geospatial data.
Nothing else without a stated purpose.

The following are never logged, in any field, at any level:

- Passwords, password hashes, access tokens, refresh tokens, API keys (raw or hash)
- `Authorization` and `Cookie` header values
- Full request or response bodies on auth endpoints
- Email addresses in routine request logs (user ID is the identifier)
- Precise user-drawn polygon coordinates in routine logs (area ID is the identifier)

Structured logs carry requestId, user ID where authenticated, endpoint, status,
duration, and domain IDs. Redaction is enforced in the logging configuration, not
left to each call site: a redacting filter and the formatters replace values
under sensitive keys (password, token, authorization, cookie, secret, hash,
email, and similar, including nested fields) and strip credential-shaped
substrings (bearer tokens, JWTs, Argon2 hashes, `key=value` secrets, email
addresses) from messages. The one exception is a hashed email (`email_hash`),
which is how login failures are correlated. Sensitive query parameters
(`token`, `access_token`, `refresh_token`, `api_key`, `key`, `password`,
`secret`, `code`, `email`) are redacted in request logs. Exception logs carry
the exception type and stack frames only, never `str(exc)`: on a SQLAlchemy
error that string contains the bound parameters (email, password hash, token
hash). Central error handlers follow the same rule, logging exception type,
method, and path. Tests assert that formatted log output, including a
simulated integrity error with bound parameters, contains no credential
material.

## Audit events

Security-relevant actions write an audit record with actor, action, target,
timestamp, and requestId. Audit records are append-only from the application's
perspective and never contain secret values.

Audited in v1:

- Registration, login success, login failure bursts, logout
- Refresh token reuse detection and session family revocation
- Password change
- Role changes and admin actions on other users' resources
- API key creation, revocation, and admin revocation
- Account deletion

## Dependencies and supply chain

- Dependencies are pinned via lockfiles (`uv.lock`, `package-lock.json`); CI
  installs frozen and fails on lockfile drift.
- Adding a dependency requires a one-line justification in the PR and a check that
  the standard library or an existing package does not already cover it. One library
  per job.
- Dependabot is enabled for both ecosystems. Security updates are reviewed and
  merged promptly; critical vulnerabilities are upgraded, not suppressed. If an
  upgrade is genuinely blocked, the exception is recorded in the PR and an issue
  with a revisit date, not silently ignored.
- gitleaks secret scanning runs on every PR. A failing scan blocks merge and is
  fixed by removing and rotating the secret, never by allowlisting it away.
- Base Docker images are pinned by version and updated through the same PR process
  as other dependencies.

## Vulnerability handling

- Suspected vulnerabilities are reported privately to the maintainer, not opened as
  public issues with exploit detail.
- Triage order: confirm, assess exposure (was data or a secret reachable), rotate
  anything exposed, fix with a regression test, then disclose in the PR description
  in factual terms.
- Fixes for security issues follow the normal branch and PR flow with the `fix/`
  prefix; there is no separate secret process for a solo project, but the PR does
  not merge until the regression test proves the fix.

## Security checklist for PRs

Self-review against this list for any PR touching auth, ownership, input handling,
background work, or dependencies:

- [ ] New routes are protected by default; any public route is justified.
- [ ] Ownership is enforced in repository queries, and cross-user access is tested.
- [ ] Request schemas exclude server-controlled fields; unknown fields are rejected.
- [ ] New inputs have explicit limits in config and validation tests at the boundary.
- [ ] No secrets, tokens, passwords, or PII in logs, responses, or error messages.
- [ ] Rate limits applied to new write or work-triggering endpoints.
- [ ] Background tasks are idempotent and re-check ownership from stored IDs.
- [ ] New dependencies justified, lockfiles updated, Dependabot and gitleaks clean.
- [ ] Audit events added for new security-relevant actions.
- [ ] Security behaviour changes are reflected in this document in the same PR.

## Deferred, explicitly

Named here so absence is a decision, not an oversight: multi-factor authentication,
external identity providers, fine-grained RBAC beyond user/admin, access-token
denylist, field-level encryption, and formal penetration testing. Each is revisited
if the project gains real users beyond a portfolio audience.

Also deferred, from the Phase 2 audit: admin read access (see the ownership
matrix), a per-user saved-area quota, refresh-session cleanup and per-user
session caps, sliding-window rate limiting (fixed windows allow a boundary
burst), security/CORS/request-id headers on unhandled-exception 500
responses, and the API-key rate-limit bucket, which waits for API keys to
exist. The analysis-submission bucket and the per-user concurrent analysis
quota are enforced.
