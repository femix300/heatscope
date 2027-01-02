# API Conventions

This document is the HTTP contract for HeatScope. Clients, including the Angular
dashboard, rely on one response shape, one error shape, and stable error codes
everywhere. A change that breaks this contract is a breaking change and follows the
versioning policy at the end of this document. Architecture rules behind the
contract live in ARCHITECTURE.md.

## Base rules

- Business endpoints live under `/api/v1`. Operational endpoints (`/healthz`,
  `/readyz`) are unversioned and do not use the response envelope.
- All request and response bodies are JSON, except file downloads from export
  endpoints. `Content-Type: application/json` is required on requests with a body;
  anything else is rejected with 415 `UNSUPPORTED_MEDIA_TYPE`. Endpoints with
  no request body (refresh, logout, reads, deletes) do not require the header.
- JSON field names are camelCase. Python code stays snake_case; Pydantic aliases
  perform the translation in one place. Query parameters are camelCase too
  (`pageSize` is not used; see pagination for the exact names).
- Timestamps are ISO 8601 in UTC with a `Z` suffix, for example
  `2026-12-24T18:30:00Z`. Dates without a time component are `YYYY-MM-DD` and mean
  a calendar date in UTC unless the field documentation says otherwise.
- Temperatures are degrees Celsius. Distances and resolutions are metres. Areas are
  square kilometres where reported. Units are part of the field name or the field
  documentation, never implied.
- Public IDs are UUIDs. Sequential internal IDs do not exist and are never exposed.
- Unknown fields in request bodies are rejected, not ignored. A client sending a
  misspelled field gets a 400 naming the field, not a silently different result.

## Resource naming

- Plural lowercase nouns for collections: `/areas`, `/analyses`,
  `/monitoring-rules`, `/alerts`, `/api-keys`.
- Kebab-case for multi-word segments. No underscores, no camelCase in paths.
- No verbs in paths. The HTTP method is the verb. Actions that do not map to CRUD
  are modelled as sub-resources or state changes, not verb endpoints, with the
  small number of explicit exceptions listed below.
- Nested paths only for true ownership where the child cannot be addressed without
  the parent: `/analyses/{analysisId}/results`, `/analyses/{analysisId}/export`.
  Everything else is a flat collection with filters. An area's analyses are
  `GET /analyses?areaId={id}`, not `GET /areas/{id}/analyses`, because an analysis
  is a first-class resource with its own ID and lifecycle.
- Path parameters are named for the resource: `{areaId}`, `{analysisId}`,
  `{ruleId}`, `{alertId}`, `{keyId}`, `{exportId}`. Never a bare `{id}` in a path
  with more than one parameter.

Good:

```
GET    /api/v1/areas
POST   /api/v1/areas
GET    /api/v1/areas/{areaId}
PATCH  /api/v1/areas/{areaId}
DELETE /api/v1/areas/{areaId}
POST   /api/v1/analyses
GET    /api/v1/analyses
GET    /api/v1/analyses/{analysisId}
GET    /api/v1/analyses/{analysisId}/results
GET    /api/v1/analyses/{analysisId}/export?format=csv
POST   /api/v1/api-keys
GET    /api/v1/api-keys
DELETE /api/v1/api-keys/{keyId}
GET    /api/v1/monitoring-rules
POST   /api/v1/alerts/mark-all-read
```

Bad, and why:

```
GET  /api/v1/getAreas                 verb in path, camelCase
POST /api/v1/area                     singular collection name
POST /api/v1/analyses/create          verb in path; POST already means create
GET  /api/v1/areas/{id}/analyses/list redundant nesting plus verb
POST /api/v1/monitoring_rules         underscores instead of kebab-case
GET  /api/v1/analysis/{id}/status     singular, and status is a field of the analysis
```

Explicit action exceptions, each justified because no resource model fits:
`POST /auth/refresh`, `POST /auth/logout`,
`POST /monitoring-rules/{ruleId}/evaluate`, `PATCH /alerts/{alertId}/read`, and
`POST /alerts/mark-all-read`. Adding another action endpoint requires the same
justification in the PR and an entry in this list.

## Methods and status codes

| Method | Meaning | Success status | Notes |
| --- | --- | --- | --- |
| GET | Read one resource or a list | 200 | No body. Safe and idempotent; clients may retry freely. |
| POST | Create a resource or submit a job | 201, or 202 for async jobs | 202 means accepted for processing, not finished. The action exceptions above (`/auth/refresh`, `/auth/logout`, `/monitoring-rules/{ruleId}/evaluate`, `/alerts/mark-all-read`) create no resource and return 200. |
| PATCH | Partial update | 200 | Only supplied fields change. Absent field means unchanged; explicit null means clear, where the field allows it. |
| PUT | Full replacement | 200 | Not used in v1. Do not add PUT endpoints without updating this table. |
| DELETE | Delete a resource | 200 | Confirmation message in the envelope. Deleting an already-deleted resource returns 404. |

Status code discipline:

- 200 for successful reads and updates. 201 only when a new resource was created,
  with the created resource in `data` and a `Location` header pointing at it.
  Registration is the exception: it issues no token and there is no user URL a
  new account can dereference (`/auth/me` needs a token), so it returns the
  created user in `data` with no `Location` header.
- 202 only for accepted asynchronous work, with the job representation in `data`.
- 400 for validation failures and malformed requests.
- 401 when credentials are missing, expired, or invalid. The client should
  re-authenticate.
- 403 when the caller is authenticated but not allowed. Retrying with the same
  credentials will not help.
- 404 when the resource does not exist, and also when it exists but belongs to
  another user. Ownership failures return 404, not 403, so the API does not confirm
  the existence of other users' resources. This is the one deliberate exception to
  a strict 401/403 split, and it applies to user-owned resources only.
- 409 for state conflicts: duplicate unique values, idempotency key reuse with a
  different payload, requesting results before an analysis succeeds.
- 413 for bodies over the size limit. 415 for an unsupported content type.
- 429 for rate limiting, with a `Retry-After` header in seconds.
- 500 for unexpected server errors. The body contains no internal detail.
- 503 when a required dependency is unavailable and the request cannot be served,
  for example the weather provider being down during a synchronous call. Async
  provider failures surface on the job instead, not as 503 at submission.

Never return 200 with an error payload. Never return an error status with a success
envelope. The status code, the `success` field, and the error code always agree.

## Response envelope

Every business endpoint returns the same envelope. There are no exceptions for
"simple" endpoints; consistency is what lets the client have one response handler.

### Single resource

```json
{
  "success": true,
  "data": {
    "id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "name": "Ikeja study area",
    "createdAt": "2026-12-24T18:30:00Z",
    "updatedAt": "2026-12-24T18:30:00Z"
  },
  "meta": {
    "requestId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "timestamp": "2026-12-24T18:30:01Z"
  }
}
```

### List

`data` is always an array for list endpoints, including when it is empty. An empty
result is a successful 200 with `"data": []`, never a 404.

```json
{
  "success": true,
  "data": [
    { "id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d", "name": "Ikeja study area" },
    { "id": "1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed", "name": "Lekki phase one" }
  ],
  "meta": {
    "requestId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "timestamp": "2026-12-24T18:30:01Z",
    "pagination": { "page": 1, "limit": 20, "total": 2, "totalPages": 1 }
  }
}
```

### Accepted asynchronous job (202)

```json
{
  "success": true,
  "data": {
    "id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
    "status": "queued",
    "stage": "queued",
    "areaId": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "dataMode": "hybrid",
    "createdAt": "2026-12-24T18:31:00Z"
  },
  "meta": {
    "requestId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "timestamp": "2026-12-24T18:31:00Z"
  }
}
```

### Error

```json
{
  "success": false,
  "error": {
    "code": "INVALID_GEOMETRY",
    "message": "Polygon is self-intersecting.",
    "details": [
      { "field": "geometry", "issue": "Ring 0 self-intersects at segment 14." }
    ]
  },
  "meta": {
    "requestId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "timestamp": "2026-12-24T18:31:05Z"
  }
}
```

Envelope rules:

- `meta.requestId` matches the `X-Request-Id` response header and the request ID in
  the server logs. A user reporting an error can quote it and the exact request can
  be found. One exception, deferred: an unhandled-exception 500 carries the
  request ID in the envelope but not yet in the `X-Request-Id` header, and
  lacks the security, CORS, and rate-limit headers other responses carry.
- `meta.timestamp` is when the response was produced, in UTC.
- `meta.pagination` appears on list responses only.
- `error.code` is a stable machine-readable value from the catalogue below. Clients
  branch on the code, never on the message.
- `error.message` is human-readable, safe to display, and may change wording
  without notice. It never contains stack traces, SQL, file paths, or internal
  service names.
- `error.details` is present for validation errors, with one entry per failing
  field. It is omitted for errors that have no field-level detail. It is never an
  empty array.
- Enum values in responses are lowercase snake_case strings: job status is
  `queued`, `running`, `succeeded`, or `failed`; data mode is `real`, `synthetic`,
  or `hybrid`. Clients must treat unknown enum values as a possible future addition
  and fail gracefully rather than crash.

## Error code catalogue

The catalogue is closed. Codes are defined in `core/errors.py` and nowhere else.
Adding a code means adding a row to this table, the enum value, and tests, in the
same PR. Codes are never renamed or reused with a different meaning; a code that is
no longer needed is deprecated in this table and removed only in a new API version.

| Code | HTTP | When to use it |
| --- | --- | --- |
| `VALIDATION_ERROR` | 400 | Request body, query, or path parameters fail schema validation. Always carries field details. |
| `INVALID_GEOMETRY` | 400 | GeoJSON parses but the geometry is unusable: wrong type, self-intersecting, empty, zero-area, out-of-range coordinates, extra geometry members (including `crs`), an antimeridian-crossing edge, or over vertex/area limits. |
| `INVALID_DATE_RANGE` | 400 | End date before start date, range longer than 92 days, or dates outside the provider's available history. |
| `UNAUTHORIZED` | 401 | No credentials, expired access token, invalid signature, or revoked API key. |
| `INVALID_CREDENTIALS` | 401 | Login failed. Deliberately does not say whether the email or the password was wrong. |
| `FORBIDDEN` | 403 | Authenticated caller lacks the required role for an admin or restricted endpoint. Not used for other users' resources; those return `NOT_FOUND`. |
| `NOT_FOUND` | 404 | Resource does not exist, or exists but belongs to another user. |
| `METHOD_NOT_ALLOWED` | 405 | The path exists but not for this method. Response carries an `Allow` header listing the permitted methods. |
| `CONFLICT` | 409 | Unique constraint violation, such as registering with an email that already has an account. |
| `IDEMPOTENCY_CONFLICT` | 409 | Idempotency key was already used with a different request payload. |
| `INVALID_STATE` | 409 | Operation not allowed in the resource's current state, such as requesting analysis results before the job succeeds. |
| `LIMIT_EXCEEDED` | 409 | A limit is reached: the per-user concurrent analysis quota (queued plus running, 3 by default) or the bounding-grid cell cap at submission. The message names the limit. |
| `PAYLOAD_TOO_LARGE` | 413 | Body exceeds the configured size limit. |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Content type is not `application/json` on an endpoint that requires it. |
| `RATE_LIMITED` | 429 | Rate limit bucket exhausted. Response carries `Retry-After`. |
| `PROVIDER_UNAVAILABLE` | 503 | A required external provider failed during a synchronous request, after retries. |
| `INTERNAL_ERROR` | 500 | Anything unexpected. Logged with a traceback under the request ID; the client sees only this code and a generic message. |

Mapping rules:

- Services raise typed errors carrying one of these codes. The central exception
  handler maps code to HTTP status using this table, so a code can never be
  returned with two different statuses from different endpoints.
- Validation failures from Pydantic are translated to `VALIDATION_ERROR` with
  field details. Raw Pydantic error output is never returned as-is; its shape is
  an implementation detail.
- Database integrity errors are translated to `CONFLICT` or `LIMIT_EXCEEDED` as
  appropriate. SQL error text never reaches the client. An integrity error that
  escapes service-level translation is logged with its traceback and returned as
  `CONFLICT` by a central handler, since the request already passed validation
  and what failed is its fit with stored state and constraints.

## Validation rules

- Validate body, query parameters, and path parameters with Pydantic at the router
  boundary, before any service code runs. Path parameters typed as UUID reject
  malformed IDs with 400, not 404.
- Reject, never silently coerce. A string where a number belongs, an unknown enum
  value, an unknown field, or a date in the wrong format is a 400 with details.
  The one permitted coercion is the standard JSON-to-type mapping Pydantic performs
  for correctly-typed values, such as an ISO string to a date.
- String fields declare minimum and maximum lengths. Names are trimmed, and a name
  that is empty after trimming is invalid. Email fields use email validation and
  are normalised to lowercase for storage and lookup.
- Numeric fields declare ranges. Resolution is 100 to 1000 metres. Threshold
  temperatures are -50 to 60 degrees Celsius. Limits are enforced in the schema so
  they appear in the OpenAPI documentation automatically.
- Cross-field rules (end date after start date, threshold ordering) are validated
  in the schema where they only need request data, and in the service where they
  need stored state. Either way the error names the fields involved.
- Geometry validation follows ARCHITECTURE.md: Polygon only, longitude-first,
  valid and non-empty with non-zero area, only `type` and `coordinates` members
  (a `crs` member is rejected, not reinterpreted), no antimeridian-crossing
  edges, and the vertex limit (1,000 total across all rings by default) and area
  limit. Ring orientation is normalised before storage and in responses.
  Failures use `INVALID_GEOMETRY`, not the generic `VALIDATION_ERROR`, so
  clients can give map-specific feedback.
- Validation error details use the JSON field name the client sent (camelCase),
  not the internal Python name. The location segment is not part of the name:
  a bad `page` query parameter is field `page`, not `query.page`, and malformed
  JSON is field `body`. Issue messages are normalised wording, never raw
  Pydantic output. Request fields are camelCase only; the snake_case spelling
  is an unknown field.
- Every 401 response carries `WWW-Authenticate: Bearer`.

## Pagination, sorting, and filtering

- List endpoints accept `page` (default 1, minimum 1, maximum 1,000,000, so the
  computed offset cannot overflow) and `limit` (default 20,
  minimum 1, maximum 100). Values outside the range are a 400, not silently clamped,
  so client bugs surface immediately.
- Pagination metadata always reports `page`, `limit`, `total`, and `totalPages`.
  Requesting a page beyond the last returns an empty list with correct metadata,
  not an error.
- Sorting uses a `sort` parameter from a per-endpoint whitelist, with a leading
  `-` for descending: `GET /analyses?sort=-createdAt`. The whitelist is documented
  per endpoint in OpenAPI. An unlisted sort value is a 400. Raw client strings are
  never passed to the database as column names.
- Default sort is `-createdAt` (newest first) on every list endpoint unless the
  endpoint documentation says otherwise. Ordering is stable: ties break on `id` so
  paging cannot repeat or skip rows.
- Filtering uses explicit named parameters per endpoint, for example
  `GET /analyses?status=succeeded&areaId={id}` and `GET /alerts?read=false`.
  Filter values are validated like any other input; an invalid enum filter is a
  400. There is no generic query language, no `filter[field]=value` syntax, and no
  client-supplied SQL fragments in any form.
- `GET /api/v1/analyses` is the caller's analysis history. Its sort whitelist is
  `createdAt`, `-createdAt`, `name`, `-name`, `status`, and `-status` (default
  `-createdAt`, ties break on `id` in the sort direction), and its filters are
  `status` (one of `queued`, `running`, `succeeded`, `failed`) and `areaId`.
  Ownership scopes the list before filters apply, so a filter matching nothing,
  including another user's `areaId`, returns an empty 200 page rather than a
  404 that would confirm the area exists.
- `GET /api/v1/monitoring-rules` lists the caller's rules. Its sort whitelist
  is `createdAt`, `-createdAt`, `name`, and `-name` (default `-createdAt`), and
  its filters are `isActive` and `areaId`. `GET /api/v1/alerts` lists the
  caller's alerts with sort whitelist `createdAt` and `-createdAt` (default
  `-createdAt`) and filters `read` and `ruleId`. Ownership scopes both lists
  before filters apply, so another user's `areaId` or `ruleId` returns an empty
  200 page. Monitoring evaluation windows, metrics, deduplication, cooldown,
  and suppression reasons are defined in ARCHITECTURE.md; the evaluate response
  carries the updated rule plus the evaluation outcome and provenance.
- Monitoring rule bounds: `name` 1-120 characters after trimming,
  `thresholdCelsius` -20 to 60, `windowDays` 1-31, `resolutionMeters` 100-1000
  (config may tighten), `cooldownMinutes` 0-10080 (omitted on create uses the
  configured default; explicit null is rejected on create and update alike).
  Creating or moving a rule checks the area/resolution pair grids within the
  cell cap and returns a `resolutionMeters` field error when it cannot. At
  most 20 active rules per user (config may lower it); creating or activating
  beyond that is 409 `LIMIT_EXCEEDED`, while inactive rules are uncapped.
  Editing an area's geometry does not revalidate its rules: a rule that no
  longer grids fails evaluation until it is edited (area or resolution, which
  re-checks feasibility) or paused.
- No-body action endpoints (`POST /monitoring-rules/{ruleId}/evaluate`,
  `PATCH /alerts/{alertId}/read`, `POST /alerts/mark-all-read`, and rule
  deletion) reject a non-empty body with 400 rather than ignoring it, and
  document 413 for oversized bodies like every body-reading route.
- Search, where an endpoint supports it, is a single `q` parameter matched against
  documented fields. It is not a substitute for structured filters.

## Authentication and authorization headers

- Access tokens are JWTs sent as `Authorization: Bearer <token>`. Access token
  lifetime is short (15 minutes by default, from settings). The token is held in
  memory by the frontend and never stored in localStorage.
- Refresh tokens travel only in an HttpOnly, Secure (in production), SameSite=Lax
  cookie scoped to the auth path. `POST /auth/refresh` reads the cookie, rotates
  the refresh token, and returns a new access token. `POST /auth/logout` revokes
  the refresh token server-side, clears the cookie, and returns 200 with a
  confirmation message in the envelope (idempotent: unknown cookies get the
  same response). Refresh tokens are never
  returned in a response body and never accepted from a header or query parameter.
- `POST /auth/login`, `/auth/register`, `/auth/refresh`, and `/auth/logout`
  reject a browser `Origin` (or `Referer`, when `Origin` is absent) that is not
  on the CORS allowlist with 403 `FORBIDDEN`. Requests with neither header,
  which means non-browser clients, are allowed.
- API keys are sent as `X-API-Key: <key>`. A request carries either a
  bearer token or an API key, not both; sending both is a 400. API keys are shown
  in full exactly once at creation and stored hashed (SHA-256 only). Keys are
  read-only: they authenticate only on `GET /analyses`, `GET /analyses/{analysisId}`,
  `GET /analyses/{analysisId}/results`, and `GET /analyses/{analysisId}/export`,
  never for writes or for managing keys themselves, which always need a bearer
  token. At most `API_KEYS_MAX_ACTIVE_PER_USER` active keys per user (10 by
  default, 1 to 50); expired and revoked keys do not count, and creating beyond
  the cap is a 409 `LIMIT_EXCEEDED`. Revoking is idempotent: a repeated
  `DELETE /api-keys/{keyId}` returns the same 200.
- `GET /analyses/{analysisId}/export?format=csv|json` (JSON by default) returns
  the export file itself as an attachment, not the envelope: JSON carries the
  analysis, statistics, provenance, and cells; CSV carries comment rows with the
  analysis name, data mode, synthetic labelling, and provenance, then one row per
  cell. It is available only after the analysis succeeds (409 `INVALID_STATE`
  before that), and an unknown format is a 400.
- Tokens and keys never appear in URLs, because URLs end up in logs and browser
  history.
- Default deny: every `/api/v1` endpoint requires authentication unless explicitly
  listed as public. Public endpoints in v1: `POST /auth/register`,
  `POST /auth/login`, `POST /auth/refresh`, and the operational endpoints.
- Authorization is checked server-side on every request: role gates at the router,
  ownership checks in the service. The frontend hiding a control is not a security
  measure and is never relied on.

## Idempotency

- `POST /api/v1/analyses` accepts an optional `Idempotency-Key` header: a
  client-generated unique key (a UUID is recommended), unique per intended
  submission. Clients that retry submissions should always send one.
- First request with a key: the job is created and the response returned normally.
  The key, the owning user, and a hash of the request payload are stored with the
  job.
- Repeat request with the same key and an identical payload: the original job is
  returned with the same status code as the original response, whether it is still
  queued or long finished. No second job is created. Replay is resolved before
  validation and the concurrent quota, and an omitted `dataMode` means the mode
  the original was accepted with, so a retry still succeeds after the configured
  default mode changes or the dates age into the archive lag.
- Same key with a different payload: 409 with `IDEMPOTENCY_CONFLICT`.
- Keys are scoped per user, enforced by a partial unique index on
  `(owner_id, idempotency_key)`. The same key value from two users is two
  unrelated submissions. Keys are retained with the analysis row.
- Other POST endpoints are not idempotent in v1 and do not accept the header.
  Adding idempotency to another endpoint follows this same contract and updates
  this section.
- GET, PATCH, and DELETE are safe to retry from the client's perspective: GET
  changes nothing, PATCH sets fields to given values, and a repeated DELETE
  returns 404 which the client treats as already-deleted.

## Rate limits

Limits are enforced per IP for unauthenticated requests and per user for
authenticated requests, using Redis-backed fixed windows. Defaults, all
configurable in settings:

| Bucket | Limit | Applies to |
| --- | --- | --- |
| Login per IP | 10 requests per minute per IP | `POST /auth/login` |
| Login per account | 5 requests per 15 minutes per account | `POST /auth/login` |
| Register | 10 requests per hour per IP | `POST /auth/register` |
| Refresh | 30 requests per hour per presented refresh token | `POST /auth/refresh` |
| Analysis submission | 20 requests per hour per user | `POST /api/v1/analyses`, on top of the general bucket |
| Monitoring evaluation | 20 requests per hour per user | `POST /api/v1/monitoring-rules/{ruleId}/evaluate`, on top of the general bucket; it fetches weather data like a submission. The bucket counts in middleware before route validation, so a request that will 400/404/409 still consumes it |
| General authenticated | 300 requests per minute per user | All other `/api/v1` endpoints with a valid access token |
| General unauthenticated | 60 requests per minute per IP | All other `/api/v1` endpoints without one; refresh and logout also count here |
| API key traffic | Counts in the general unauthenticated per-IP bucket for now | A dedicated per-key bucket (120 requests per minute per key) is deferred; the IP bucket is stricter, so keys are never less limited than intended |

- Exceeding a limit returns 429 with code `RATE_LIMITED` and a `Retry-After`
  header. Responses include `X-RateLimit-Limit` and `X-RateLimit-Remaining` on
  limited endpoints, for the most specific bucket that applied, so clients can
  back off before being rejected. All three headers are exposed through CORS.
- Windows are fixed, not sliding: a burst straddling a window boundary can
  briefly reach twice the limit. Accepted for v1; a sliding window is
  deferred.
- Rate limiting is abuse protection, not a pricing mechanism. Limits are set high
  enough that normal dashboard use never reaches them; hitting one indicates a
  client bug or abuse, and the logs should make which one obvious.
- Polling job status is expected behaviour and sits in the general bucket. Clients
  poll at most every 2 seconds per job and stop on terminal states; the frontend
  implements this and the API documentation states it for other clients. The
  frontend schedules each poll after the previous response arrives (so a slow
  response still counts), backs off exponentially up to 30 seconds after
  repeated transient failures, and stops polling on a permanent failure
  (400/401/403/404) instead of retrying it forever.

## Async job contract

- Submitting an analysis returns 202 and the job representation immediately. The
  client polls `GET /api/v1/analyses/{analysisId}` for `status` and `stage`, and
  lists past submissions through `GET /api/v1/analyses` (see pagination,
  sorting, and filtering above for its sort whitelist and `status`/`areaId`
  filters).
  Progress is a stage name (`queued`, `gridding`, `fetching`, `classifying`,
  `persisting`, `completed`, `failed`), not a percentage.
- Status values: `queued`, `running`, `succeeded`, `failed`. Terminal states are
  `succeeded` and `failed` and never change state again. A failed analysis is
  re-run by submitting a new one; there is no retry endpoint.
- A failed job carries `errorCode` (from the catalogue) and `errorMessage` (safe to
  display) on the job representation. Provider failures during execution appear
  here, not as an HTTP error on the poll request; polling a failed job is a
  successful 200.
- Results are fetched from `GET /api/v1/analyses/{analysisId}/results` only after
  the job succeeds. Requesting results earlier returns 409 with `INVALID_STATE`
  and the current status in the details.
- Results include summary statistics, the GeoJSON feature collection of grid cells,
  the data mode, and full provenance (including `observationCount`, the hourly
  observations summarised per cell). Every cell feature carries its temperature
  values, heat classification, and whether its value includes synthetic variation.
  `bandCounts` counts cells per heat band; it is not an area share, because
  clipped edge cells cover less ground than full cells. The statistics mean is
  area-weighted for the same reason. Statistics also record `heatThresholds`
  (`moderateCelsius`, `highCelsius`, `veryHighCelsius`): the band edges in
  force when the analysis was classified, so legends stay truthful if the
  configured thresholds are tuned later. `heatThresholds` is null only on
  analyses completed before thresholds were recorded; clients must show those
  bands by name without numeric thresholds rather than assuming the current
  defaults.
- A succeeded result is immutable: the results response carries an `ETag` and
  `Cache-Control: private`, and a request whose `If-None-Match` matches returns
  304 with no body. Responses over 1 KB are gzip-compressed when the client
  sends `Accept-Encoding: gzip`.
- At most the configured number of analyses (3 by default,
  `ANALYSIS_MAX_CONCURRENT_PER_USER`) may be queued or running per user;
  submissions beyond that return 409 `LIMIT_EXCEEDED`. Idempotent replays do
  not count as new work.
- Transient failures retry automatically with bounded backoff and the job
  returns to `queued` between attempts, with `retryCount` incremented and the
  last error visible. That includes provider outages, archive data that is
  not published yet (a short or null-holed Open-Meteo series), worker soft
  time limits, and database connection loss. Validation, geometry, limit,
  malformed-response, and implausible-data failures are terminal immediately.

## Example contract: creating an analysis

Request:

```http
POST /api/v1/analyses
Authorization: Bearer <access-token>
Idempotency-Key: 00000000-0000-4000-8000-000000000001
Content-Type: application/json
```

```json
{
  "name": "Ikeja heat check, November 2026",
  "areaId": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "startDate": "2026-11-01",
  "endDate": "2026-11-24",
  "resolutionMeters": 500,
  "dataMode": "hybrid"
}
```

Field rules: `name` is 1 to 120 characters. `areaId` must reference an area owned
by the caller, otherwise 404. `startDate` must not be before 1940-01-01 (the
archive begins in 1940, in every mode) or after `endDate`, the range must not
exceed 92 days, and real/hybrid end dates must not fall inside the archive lag
(the error names the latest available date), otherwise `INVALID_DATE_RANGE`.
`resolutionMeters` is a strict integer from 100 to 1000 (strings and floats are
rejected), and the bounding grid must fit the cell cap and the caller must be
under the concurrent analysis quota, otherwise 409 `LIMIT_EXCEEDED`. `dataMode`
is one of `real`, `synthetic`, `hybrid` and defaults to the configured provider
(`hybrid` unless changed) when omitted. The area polygon is snapshotted at
submission, so editing the area afterwards does not change the analysis;
deleting the area deletes its analyses with it.

Response, 202 Accepted:

```json
{
  "success": true,
  "data": {
    "id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
    "name": "Ikeja heat check, November 2026",
    "areaId": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "status": "queued",
    "stage": "queued",
    "dataMode": "hybrid",
    "startDate": "2026-11-01",
    "endDate": "2026-11-24",
    "resolutionMeters": 500,
    "retryCount": 0,
    "createdAt": "2026-12-24T18:31:00Z",
    "updatedAt": "2026-12-24T18:31:00Z",
    "startedAt": null,
    "completedAt": null,
    "errorCode": null,
    "errorMessage": null
  },
  "meta": {
    "requestId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "timestamp": "2026-12-24T18:31:00Z"
  }
}
```

Nullable fields are present with `null` values rather than omitted, so clients can
rely on a fixed shape for a resource across its lifecycle. This applies to every
resource representation, not only analyses.

## Versioning and breaking changes

- The version is in the path: `/api/v1`. There is no version header negotiation.
- Within v1, only backwards-compatible changes are allowed: adding endpoints,
  adding optional request fields, adding response fields, adding enum values
  (clients are required to tolerate unknown enum values), and relaxing validation
  in ways that accept previously-rejected input only where that cannot change the
  meaning of existing requests.
- Breaking changes require `/api/v2`: removing or renaming fields or endpoints,
  changing a field's type or meaning, tightening validation so previously-valid
  requests fail, changing error codes or their HTTP mapping, changing the envelope.
- When v2 exists, v1 keeps working until the dashboard and any known clients have
  moved. Removing v1 is announced in the changelog with a removal date. For a
  portfolio project this is discipline, not ceremony: it is how real APIs avoid
  breaking their clients.
- Deprecations inside a version are marked in the OpenAPI description and the
  changelog, with the replacement named. Deprecated behaviour is not removed
  silently in a patch change.

## OpenAPI documentation requirements

The OpenAPI specification is generated by FastAPI from the code and is part of the
contract, not an afterthought. Every endpoint declares:

- A summary in imperative form ("Create an area", "List analyses") and a
  description where behaviour is non-obvious: ownership rules, limits, async
  behaviour, polling guidance.
- Request and response schemas with field descriptions, constraints, and at least
  one realistic example per request body. Examples use plausible Lagos-area data,
  not lorem ipsum or placeholder strings.
- Every error response the endpoint can return, by status code, with the error
  codes possible at that status. An endpoint that can return 409 says which
  conflicts produce it.
- Authentication requirements, so the generated docs show which endpoints are
  public.
- Units and coordinate order on every field where they apply: degrees Celsius,
  metres, longitude-first GeoJSON.

Validation failures are documented and returned as 400 `VALIDATION_ERROR`;
the schema never advertises FastAPI's default 422, which this API does not
return. Authenticated endpoints declare the Bearer security scheme. Refresh
and logout are cookie-authenticated instead: the cookie name is configurable
in settings (default `heatscope_refresh`), so they document the cookie in
their descriptions rather than declaring a static cookie scheme that could
name the wrong cookie.

The Angular client's API types are generated from this specification into
`frontend/src/app/api/generated/` from the committed snapshot at
`frontend/src/app/api/openapi.json`. Hand-written duplicates of envelope,
error, or resource types in the frontend are a defect. Regenerating with
`npm run generate:api` in `frontend/` after an API change is part of the same
PR when the dashboard consumes the change; CI fails when the snapshot or the
generated types are stale.

## API checklist for a PR

- Paths follow the naming rules; no new verb endpoints without justification and a
  list entry.
- Status codes match the method table; errors use catalogue codes with the mapped
  HTTP status.
- Responses use the envelope; lists paginate with metadata; empty lists are 200.
- Validation rejects bad input with field details; unknown fields are rejected.
- Ownership failures return 404; role failures return 403; missing credentials
  return 401.
- New list endpoints declare pagination, sort whitelist, and filters explicitly.
- OpenAPI summary, descriptions, examples, and error responses are complete.
- Breaking changes follow the versioning policy instead of mutating v1.
