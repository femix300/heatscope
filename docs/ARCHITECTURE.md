# Architecture

This document describes how HeatScope is structured, where code belongs, and which
boundaries must not be crossed. It is prescriptive: new code follows it, and a change
that needs to break a rule here changes this document in the same PR with the reason
stated. API-level rules live in API_CONVENTIONS.md. Style rules live in
CODING_STANDARDS.md.

## System shape

HeatScope is a modular monolith plus a separate background worker process.

- One FastAPI application serving the HTTP API.
- One Angular application serving the dashboard.
- One PostgreSQL database with the PostGIS extension. Postgres is the source of
  truth for users, areas, analysis jobs, results, monitoring rules, and alerts.
- Redis as the Celery broker, result backend for task state only, cache, and rate
  limit store. Redis is never the permanent store for anything a user can see. If
  Redis is flushed, no user data is lost; at most, queued tasks need re-enqueueing
  from job rows in Postgres.
- A Celery worker process and a Celery Beat scheduler process, running the same
  backend codebase as the API. They are separate processes, not separate services
  with separate codebases.
- Docker Compose runs all of the above locally with one command.

Explicitly out of scope for v1: microservices, Kubernetes, a shared-package
monorepo, an external identity provider, machine learning models, IoT ingestion,
multi-tenant billing. Each of those solves a problem this project does not have.
Adding one requires a written justification in the PR that introduces it.

Why a modular monolith: the domain is one product with one database and one team
of one. Module boundaries inside the codebase give the same separation of concerns
as service boundaries, without network calls, distributed transactions, or
deployment coordination between the parts. The worker is split out only because
analysis jobs are CPU-bound and long-running, and must not block request handling.

```mermaid
flowchart LR
    Browser[Angular dashboard] -->|HTTPS JSON, Bearer JWT| API[FastAPI API]
    Scripts[Scripts and tools] -->|X-API-Key, read-only| API
    API --> DB[(PostgreSQL + PostGIS)]
    API --> Redis[(Redis broker and cache)]
    Beat[Celery Beat] --> Redis
    Redis --> Worker[Celery worker]
    Worker --> DB
    Worker --> Weather[Open-Meteo ERA5 archive]
    Worker --> Synthetic[Deterministic synthetic field]
```

## Repository layout

```
heatscope/
  backend/
    app/
      main.py                  app factory and composition root
      core/
        config.py              settings; the only module that reads os.environ
        logging.py             structured JSON logging setup
        errors.py              AppError hierarchy and error code catalogue
        envelope.py            success and error response builders
        security.py            password hashing, JWT issue and verification
        pagination.py          page/limit parsing and pagination metadata
        rate_limit.py          rate limit definitions and key functions
        middleware.py          request id, security headers, request logging
      modules/
        auth/
        users/
        areas/
        analyses/
        monitoring/
        api_keys/
      integrations/
        weather/
          provider.py          WeatherDataProvider protocol and shared types
          open_meteo.py        OpenMeteoProvider
          synthetic.py         SyntheticWeatherProvider
          hybrid.py            HybridWeatherProvider
          factory.py           builds the configured provider
        storage/
          provider.py          StorageProvider protocol
          local.py             LocalStorageProvider
        email/
          provider.py          EmailProvider protocol
          console.py           development implementation that logs instead of sending
      geospatial/
        geometry.py            GeoJSON parsing and validation with Shapely
        grid.py                grid cell generation in a projected CRS
        classification.py      heat classification thresholds and assignment
      workers/
        celery_app.py          Celery application, queue, and Beat schedule
        tasks.py               task entry points; thin wrappers over services
      db/
        session.py             engine and session factory
        base.py                declarative base and shared column mixins
        migrations/            Alembic environment and migration scripts
    tests/
      unit/
      integration/
      factories.py             test data factories shared by both suites
    pyproject.toml
    uv.lock
  frontend/
    src/app/
      core/                    auth service, HTTP interceptors, route guards
      features/
        auth/
        dashboard/
        areas/
        analyses/
        monitoring/
      shared/                  components used by two or more features
      api/                     generated client types from the OpenAPI spec
    package.json
    package-lock.json
  docs/
  tools/                       repository check scripts used by CI
  docker-compose.yml
  .env.example
```

Rules for the layout:

- Backend feature code lives in `backend/app/modules/<feature>/`. There is no
  top-level `services/`, `controllers/`, or `repositories/` folder collecting code
  from every feature. Layer folders inside a module, not across the app.
- Cross-cutting code shared by two or more modules lives in `core/` under a
  specific name. There is no `utils.py`, `helpers.py`, or `common.py` anywhere.
- Code that talks to an outside system lives in `integrations/` behind a protocol.
  Vendor SDKs and vendor response shapes do not appear outside that folder.
- Pure geospatial computation lives in `geospatial/`. It imports no FastAPI, no
  SQLAlchemy, and no settings. It takes values and returns values, so it can be
  unit tested without a database or an HTTP client.
- Frontend feature folders mirror backend modules where the feature exists on both
  sides. A component moves to `shared/` only when a second feature actually uses it.

## Module grammar

Every backend feature module has the same files, named for the feature. Example for
the areas module:

```
modules/areas/
  __init__.py
  router.py          HTTP routes and dependency wiring
  schemas.py         Pydantic request and response contracts
  service.py         business rules
  repository.py      persistence, behind a protocol
  models.py          SQLAlchemy models
  dependencies.py    FastAPI Depends providers for this module
```

A module only gets the files it needs. A module with no tables of its own has no
`models.py`. A module with no HTTP surface (none exist today) has no `router.py`.
Do not create empty files to complete the set.

### Router layer

Belongs here:

- Route definitions: path, method, status code, response model, tags, summary.
- Parsing and validating input through Pydantic schemas and typed parameters.
- Authentication and role dependencies applied at router level.
- Calling exactly one service method per handler in the normal case, then shaping
  the result into the response envelope.
- Translating nothing: errors raised by the service propagate to the central
  exception handlers.

Does not belong here:

- Business rules, conditionals about domain state, or calculations.
- Database queries, session handling, or transaction management.
- Calls to external services.
- Hand-built error responses. A handler never returns an error envelope directly
  and never sets an error status code manually.

### Schema layer

Belongs here:

- Pydantic models for request bodies, query parameters, and responses.
- Field constraints: length limits, numeric ranges, enum values, format checks.
- Alias configuration so JSON is camelCase while Python stays snake_case.
- Response shaping: exactly the fields the API contract promises, nothing more.

Does not belong here:

- Database access or calls to services.
- Business validation that needs stored state (for example, whether an area
  belongs to the caller). That is a service concern. Schemas validate shape;
  services validate meaning.
- ORM models. A schema is never a SQLAlchemy model and never inherits from one.

### Service layer

Belongs here:

- Business rules and use-case orchestration: ownership checks, state transitions,
  limit enforcement, deduplication decisions, alert triggering decisions.
- Coordination across repositories and integrations within one use case.
- Raising typed `AppError` subclasses with catalogue codes when a rule is broken.
- Transaction boundaries: the service decides what must succeed or fail together.

Does not belong here:

- FastAPI types (`Request`, `Response`, `Depends`, HTTP status codes). A service
  does not know it is being called over HTTP.
- SQLAlchemy sessions, queries, or ORM model construction for persistence. The
  service talks to repository protocols.
- HTTP calls to external services. Those go through integration protocols.
- Reading settings directly for values that should be injected. Services receive
  the configuration values they need as constructor arguments, so tests can pass
  different limits without touching the environment.

Services receive their dependencies through the constructor: repository protocols,
integration protocols, a clock where time matters, and plain configuration values.
This is what makes hand-written fakes in unit tests possible.

Deferred cleanup, recorded so the gap is explicit: the auth service still
returns the ORM `User` model (there is no `UserResult` DTO yet, unlike
`AreaResult`), services construct ORM models for persistence, database error
translation sits in the service rather than below it, and `core/pagination.py`
still imports FastAPI query types instead of being framework-free.

### Repository layer

Belongs here:

- All SQLAlchemy queries for the module's tables, and only those queries.
- Mapping between ORM rows and the plain objects or dataclasses the service uses.
- Query-level concerns: indexes assumed, eager loading, ordering, pagination
  applied at the database, PostGIS spatial predicates.

Does not belong here:

- Business rules. A repository does not decide whether an operation is allowed;
  it executes the read or write it was asked for.
- HTTP concepts, envelope building, or error codes meant for clients. A missing
  row is returned as `None` or raised as a domain-level not-found that the service
  translates; the repository does not invent API responses.
- Cross-module joins that reach into another module's tables directly. If a use
  case needs data from two modules, the service calls both repositories.

Each repository is defined as a `Protocol` with a SQLAlchemy implementation beside
it. Unit tests implement the protocol with an in-memory fake. The protocol lists
only the methods the service actually calls; it is not a generic CRUD interface.

### Model layer

Belongs here:

- SQLAlchemy table definitions: columns, types, constraints, indexes, foreign keys
  with explicit delete behaviour, PostGIS geometry columns with SRID.
- Database-level invariants that must hold regardless of application code:
  uniqueness constraints, check constraints, not-null.

Does not belong here:

- Business logic methods that need other tables or external state.
- Serialisation to API JSON. That is the schema layer's job. ORM models are never
  returned from a router, directly or nested inside a response.

### Integration layer

Belongs here:

- One folder per external concern (weather, storage, email), each with a protocol
  defining what the rest of the system needs, and implementations per vendor or
  strategy.
- Translation between vendor shapes and internal types. Timeouts, retries with
  bounded backoff, and vendor error mapping to internal error types.
- Caching of vendor responses where the caching rules below allow it.

Does not belong here:

- Business decisions. A provider returns normalised data; whether that data
  breaches a monitoring threshold is a service decision.
- Leaked vendor types. Nothing outside `integrations/weather/` imports an
  Open-Meteo response model.

### Worker layer

Belongs here:

- Celery application configuration, queue names, Beat schedule.
- Task functions that are thin wrappers: load identifiers from the task payload,
  construct the service with real dependencies, call it, record the outcome.

Does not belong here:

- Business logic duplicated from services. The monitoring evaluation that runs on
  a schedule is the same service method the API would call; the task only triggers
  it.
- Large payloads. Tasks carry IDs, not geometries, result sets, or user records.
  The worker loads current state from Postgres, which also makes retries safe.

## Dependency rules

1. Dependencies flow one way: router -> service -> repository -> database.
   Integrations and geospatial code are called by services, never the reverse.
2. A module may import from `core/`, `integrations/`, `geospatial/`, and `db/`.
   A module must not import another module's internals. Cross-module interaction
   goes through the other module's service, injected as a dependency, or through
   identifiers passed between use cases. If two modules import each other, the
   boundary is wrong and gets redesigned, not worked around.
3. `core/` imports nothing from `modules/`, `integrations/`, or `workers/`.
4. `geospatial/` imports only the standard library and geospatial libraries.
5. Nothing imports from `workers/` except the Celery entry point and tests.
6. No circular imports. Python will usually enforce this by failing; the fix is a
   boundary change, never a deferred import inside a function to hide the cycle.
7. Frontend: feature folders do not import from each other. Shared code lives in
   `core/` (application-wide services) or `shared/` (reusable UI). The generated
   API client in `api/` is imported by features; features never hand-write
   envelope or error types.

## Composition root

`backend/app/main.py` is the single composition root for the API process. It:

- Loads and validates settings. Invalid configuration stops startup with a clear
  message; the app never starts half-configured.
- Creates the database engine and session factory.
- Constructs repositories, integration implementations, and services, and wires
  them into routers through FastAPI dependency providers.
- Installs middleware in the fixed order below and registers exception handlers.
- Mounts operational endpoints (`/healthz`, `/readyz`) and the versioned API
  router under `/api/v1`.

The worker has its own small composition root in `workers/celery_app.py` that
constructs the same services with the same implementations. Construction logic
shared by both roots lives in one place so the API and worker cannot drift into
different wiring.

There is no dependency injection container or framework. Constructor injection plus
FastAPI `Depends` is the whole mechanism. If wiring a new module takes more than a
few lines in the composition root, the module probably has too many dependencies.

## Middleware order and rationale

Middleware runs in this fixed order for every request. Changing the order is an
architecture change and updates this document in the same PR.

1. **Request ID.** Reads `X-Request-Id` from the incoming request if present and
   well-formed, otherwise generates a UUID. Stored on request state, echoed in the
   response header, included in every log line and every response envelope. This
   runs first so that even failures in later middleware are traceable.
2. **Security headers.** Sets `X-Content-Type-Options: nosniff`,
   `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and
   `Strict-Transport-Security` in production. Applied to error responses too,
   which is why it sits near the outside.
3. **CORS.** Allowlist of known frontend origins from settings. Never a wildcard
   origin combined with credentials. Preflight requests are answered here and do
   not reach routers or rate limiting.
4. **Request logging.** One structured log line per request on completion: method,
   path, status, duration, request ID, and authenticated user ID when present.
   `Authorization` and `Cookie` headers are never logged. Query strings are logged
   only after redacting known sensitive parameter names.
5. **Body size limit.** JSON bodies are capped (1 MB by default, from settings),
   counted on the request stream so chunked encoding cannot bypass the cap.
   Oversized bodies are rejected before parsing, so a large payload cannot consume
   memory in validation. File upload endpoints, when they exist, have their own
   separate limits and do not use the JSON path.
6. **CSRF origin check.** Login, register, refresh, and logout reject an
   `Origin` or `Referer` that is not on the CORS allowlist (see SECURITY.md).
   Runs before rate limiting so a forged request cannot consume a bucket.
7. **Rate limiting.** Separate buckets for login (per IP and per account),
   register, and refresh, plus general per-user and per-IP buckets for the rest
   of the API prefix (see API_CONVENTIONS.md for the numbers). The authenticated
   bucket is chosen by verifying the access token here; the router dependency
   still performs the authoritative authentication and user lookup.
8. **Routers.** The `/api/v1` business routes and the unversioned operational
   routes.
9. **Exception handlers.** Registered for `AppError`, validation failures, and
   unhandled exceptions. This is the only place errors become HTTP responses. It
   is conceptually last: anything raised inside routing or services lands here.

Authentication itself is a FastAPI dependency, not middleware, because which routes
are public is a routing decision. Default deny: a route requires authentication
unless it is explicitly marked public in the router, and public routes are listed
in the security review checklist for the PR that adds one.

## Request lifecycle walkthrough

A request to create an area, end to end:

1. The Angular client sends `POST /api/v1/areas` with a bearer access token and a
   JSON body containing a name and a GeoJSON polygon.
2. Request ID middleware assigns or propagates the ID. Security headers and CORS
   are applied. The body size limit passes. Rate limiting checks the user's bucket.
3. The areas router matches. The authentication dependency verifies the JWT
   signature, issuer, audience, and expiry, and produces the current user. A
   missing or invalid token stops here with 401; the handler never runs.
4. Pydantic validates the body against the create-area schema. A malformed body
   stops here with 400 and field-level details.
5. The handler calls the areas service with the validated input and the current
   user's ID. The handler contains no further logic.
6. The service validates the geometry through the geospatial layer (valid polygon,
   vertex and area limits) and asks the repository to persist the area. Any
   rule failure raises a typed `AppError`. A per-user saved-area quota is
   deferred: no area count limit is checked today.
7. The repository inserts the row with the geometry stored as PostGIS
   `geometry(Polygon, 4326)` and returns the stored record.
8. The service returns the result. The router shapes it through the response schema
   and wraps it in the success envelope with status 201.
9. Request logging emits one line with the request ID, path, status, and duration.
10. If any step raised an `AppError`, the exception handler builds the error
    envelope instead, with the same request ID. Unhandled exceptions become a 500
    with code `INTERNAL_ERROR` and no internal detail in the body; the full
    traceback goes to the logs under the same request ID.

## Async analysis pipeline

Analysis is the core use case and the reason the worker exists. The pipeline is a
persisted job, not a fire-and-forget task.

### Submission

1. `POST /api/v1/analyses` validates the request, resolves the area (which must
   belong to the caller), and checks submission limits.
2. The service validates cheaply before enqueueing: ownership, date range
   (including the 1940 archive start and the archive-lag rule for real/hybrid
   modes), resolution bounds, the stored polygon against the area/vertex
   caps, and the bounding-grid cell-count pre-check, so oversized or
   too-recent work is rejected at the API instead of in the worker. Under a
   per-owner advisory lock it enforces the concurrent quota
   (`ANALYSIS_MAX_CONCURRENT_PER_USER` queued plus running, 3 by default),
   then inserts an analysis row in state `QUEUED` with the full request
   configuration: area, a snapshot of the validated area polygon, date
   range, resolution, data mode, `queued_at`, and the idempotency key and
   payload hash if supplied. Editing the area afterwards does not change
   what the analysis measures; deleting the area cascades and erases its
   analyses. The synthetic seed and version come from configuration and are
   recorded in provenance at completion.
3. The service enqueues the Celery task carrying only the analysis ID, then
   returns 202 with the job representation. The row is committed before the task
   is enqueued, so a worker can never pick up a task for a job that does not exist
   yet. If enqueueing fails after the commit, the row remains `QUEUED` and a
   periodic sweeper re-enqueues stale queued jobs; the client still received a job
   ID it can poll.
4. A repeated submission with the same idempotency key and the same configuration
   returns the original job instead of creating a second one, resolved before
   validation and quota so a retry survives config changes. The same key with a
   different configuration is a 409 conflict. See API_CONVENTIONS.md.

### Execution stages

The worker runs these stages in order, updating the stage name on the job row as
it goes. Progress is a stage name, not a percentage: the pipeline has discrete
steps and a number would claim precision the worker does not have. Each stage is
a function in the service or geospatial layer that can be unit tested without
Celery.

1. **Claim.** Transition `QUEUED -> RUNNING` with one conditional update that
   only succeeds from `QUEUED` and only once the row is due
   (`next_attempt_at` null or elapsed, so a retry delivered early cannot jump
   its backoff). The claim stamps a fresh attempt token and clears the last
   error. Every later transition of the attempt must present that token:
   this fencing is what prevents two workers, duplicate delivery, or a
   sweeper-reset attempt that was merely slow from running the same job
   twice, duplicating its cells, or failing a row a newer attempt owns. A
   stale `RUNNING` row whose heartbeat has expired is first reset to `QUEUED`
   by the sweeper (below), never claimed directly.
2. **Load and validate.** Load the analysis by ID (the worker's one
   non-owner-scoped read; owner and area come from the stored row, not the
   task payload) and check the attempt token still owns it. Re-validate the
   submission snapshot geometry, falling back to the live area only for rows
   submitted before snapshots; stored data is not assumed valid forever.
3. **Generate grid.** Build grid cells over the polygon at the requested
   resolution, in a projected CRS, capped at the maximum cell count. Stage: `gridding`.
4. **Fetch weather.** Call the configured provider for the date range and the
   grid cell centres. External calls have explicit timeouts. Stage: `fetching`.
5. **Apply synthetic variation** when the data mode requires it, inside the
   hybrid provider, using the configured seed so a retry reproduces identical
   cells.
6. **Compute statistics and classification.** Mean, minimum, maximum, and the
   heat classification per cell and area-weighted statistics overall. The
   thresholds used for classification are recorded in the statistics
   (`heatThresholds`) so results remain truthful if configuration changes
   later; analyses completed before this was recorded return
   `heatThresholds: null` and are labelled as such. Stage: `classifying`.
7. **Persist results.** Replace any previous cells for this analysis and write the
   new cells, summary statistics, and provenance in one transaction. Replacing
   rather than appending is what makes a retry after a partial failure safe.
   Stage: `persisting`. Cells are stored as `geometry(MultiPolygon, 4326)`
   because a clipped cell can split into a MultiPolygon.
8. **Complete.** Transition to `SUCCEEDED` with completion timestamp, in the
   same transaction as the cells. Stage: `completed`.

On failure, the job records the error code and a safe message. Only transient
failures retry, with bounded exponential backoff through Celery
(`ANALYSIS_MAX_RETRIES`, recorded in `retry_count`): provider outages, archive
data not published yet (a short or null-holed Open-Meteo series), worker soft
time limits, and database connection loss. The row returns to `QUEUED` between
attempts with `queued_at` and `next_attempt_at` recording the backoff, so the
schedule lives in Postgres and not only in the broker. Validation, geometry,
limit, malformed-response, and implausible-data failures are terminal
immediately, because retrying them can never succeed. After the final attempt
the job transitions to `FAILED`. A failed analysis is re-run by submitting a
new one, not by resurrecting the old row, so history stays honest; there is
no retry endpoint. A Beat sweeper every five minutes atomically claims stale
due `QUEUED` rows (bumping `queued_at` in the same update, so two sweepers
cannot both re-enqueue one row) and resets `RUNNING` rows whose heartbeat is
older than the Celery soft time limit (a dead worker) back to `QUEUED`.
Each reset consumes a retry and clears the attempt token; a job that
exhausts its retries this way fails terminally instead of looping forever.

### Job state machine

States: `QUEUED`, `RUNNING`, `SUCCEEDED`, `FAILED`. No other states exist in v1.
Cancellation is not supported in v1 and is not represented as a state.

- `QUEUED -> RUNNING` on claim.
- `RUNNING -> SUCCEEDED` on completion.
- `RUNNING -> FAILED` on final failure.
- `RUNNING -> QUEUED` on a transient failure with retries left.
- `RUNNING -> QUEUED` by the stale-job sweeper when the heartbeat is older
  than the soft time limit, meaning the worker died mid-job, consuming a
  retry; `RUNNING -> FAILED` when no retries remain.
- `FAILED` and `SUCCEEDED` are terminal; neither ever changes state again.

Every transition is a conditional update from the expected current state and,
while running, the current attempt token. Code never sets a state
unconditionally. Timestamps recorded: `created_at`, `queued_at`,
`next_attempt_at`, `started_at`, `completed_at`, plus `heartbeat_at` while
running.

### Monitoring and alerts

Celery Beat triggers `monitoring.evaluate_rules` every
`MONITORING_EVALUATION_INTERVAL_MINUTES` (60 by default, bounded 5-10080). A
session-level Postgres advisory lock on a dedicated connection guards the
run: an overlapping delivery is skipped whole rather than queued. The run
loads at most `MONITORING_EVALUATION_BATCH_SIZE` (50 maximum) active rules,
least-recently-evaluated first with never-evaluated rules first of all, so a
batch cap rotates through every rule instead of starving the tail. Each rule
evaluates independently: one rule's provider or data failure is logged and
counted, never failing the whole run. A soft time limit is re-raised, not
swallowed; rules the run never reached keep their old `last_evaluated_at`
and sort first next time. If acquiring the lock or listing rules fails, the
task fails and the next Beat tick is the retry; there is no Celery autoretry
to pile up behind a database outage. At most 20 active rules per user
(`MONITORING_MAX_ACTIVE_RULES_PER_USER`, config may only lower it), enforced
under a per-owner advisory lock on create and activation. A rule can also be
evaluated immediately through `POST /api/v1/monitoring-rules/{ruleId}/evaluate`;
inactive rules return 409 `INVALID_STATE` there and are skipped on schedule.

Evaluation grids the rule's area at its resolution and fetches through the same
weather provider factory and baseline cache as analyses. The metric is the
area-weighted mean of cell means (`mean_temperature`), the maximum cell maximum
(`max_temperature`), or the minimum cell minimum (`min_temperature`), compared
to the threshold with `gt`, `gte`, `lt`, or `lte`. The window is `windowDays`
long. Real and hybrid windows end `OPEN_METEO_ARCHIVE_LAG_DAYS` before today
(UTC), because archive data inside the lag is incomplete; synthetic windows end
today. This is periodic evaluation of the latest complete window, not live
satellite monitoring, and provenance plus `containsSynthetic` travel with every
evaluation and alert exactly as they do with analysis results. The rule records
its last evaluation time, observed value, window, condition outcome, and last
alert time, both stamped at evaluation completion. The provider call runs
without holding a database connection; the final persist re-reads the rule
and area under row locks and compares every material field, including area
geometry and name, against the pre-fetch snapshot. A rule edited, paused,
renamed-area, or deleted mid-evaluation is not persisted over: manual
evaluation returns 409 (changed) or 404 (deleted), and a scheduled run
counts it skipped. Cooldown is decided from the fresh `last_*` state under
that lock. Creating a rule, or changing its area or resolution, checks grid
feasibility up front; editing an area's geometry does not revalidate its
rules, so a rule that no longer grids fails evaluation until edited or
paused. Editing a rule's area, metric, operator, threshold, window, data
mode, or resolution clears the last-evaluation fields, because they measured a
different condition.

Alert deduplication is a database constraint, not application hope: an alert has
a unique identity of rule, area, window start, window end, metric, operator,
threshold snapshot, data mode, and resolution, enforced by a unique
constraint; the alert records that resolution as `resolutionMeters`. Only
that constraint's conflict is treated as a duplicate; any other integrity
failure surfaces. Re-evaluating the same
window reports `suppressedReason: duplicate_window` and creates no second
alert. A per-rule cooldown additionally suppresses a continuing breach in a new
window until the configured interval since the last alert has passed; if the
condition cleared in between, the next breach alerts immediately even inside
the cooldown. Suppression reasons are `none`, `duplicate_window`, `cooldown`,
and `condition_not_met`. Rules and alerts are owner-scoped, a rule can only
reference an area its owner owns, and deleting an area cascades its rules and
alerts so a scheduled run never loads a rule whose area is gone.

## Geospatial rules

- Input geometry is GeoJSON. Coordinate order is longitude first, latitude second,
  everywhere: API, storage, and output. This is stated in the OpenAPI description
  of every geometry field because it is the single most common integration error.
- Accepted geometry types in v1: `Polygon` only. `MultiPolygon`, points, and lines
  are rejected with `INVALID_GEOMETRY`. Supporting more types later is an API
  addition, not a silent widening.
- Validation with Shapely before storage: geometry must be non-empty, valid
  (no self-intersection), closed rings, coordinates within longitude -180 to 180
  and latitude -90 to 90, vertex count at or below the configured maximum
  (default 1000, total across all rings), and geodesic area above zero and at or
  below the configured maximum (default 2500 square kilometres). The geometry
  object may contain only `type` and `coordinates`; extra members, including a
  `crs` naming another projection, are rejected. Edges crossing the antimeridian
  (a longitude jump over 180 degrees) are rejected because a single stored
  Polygon cannot represent the split geometry. Rings are oriented before area
  calculation and storage (exterior counter-clockwise, holes clockwise) so hole
  area subtracts regardless of input winding. Invalid geometry is otherwise
  rejected, never repaired silently; a repaired polygon is a different area than
  the user drew.
- Storage: PostGIS `geometry(Polygon, 4326)` with a GiST index for areas.
  Clipped grid cells can be `MultiPolygon` when a hole or concavity splits a
  cell, so the Phase 4 cell column is `geometry(MultiPolygon, 4326)`. Area
  and cell geometry columns always carry SRID 4326. A geometry without an
  SRID is a bug.
- Grid generation and distance work happen in a projected CRS, because metres do
  not exist in degrees. The projected CRS is the UTM zone containing the polygon
  centroid, determined at runtime, using the northern EPSG code in both
  hemispheres so equator-straddling polygons keep one alignment. Cells are
  generated as squares of `resolution_meters` in that CRS, clipped to the
  polygon, oriented, then transformed back to EPSG:4326 for storage and
  GeoJSON output. A cell centre is the weather sample point and always lies
  inside its clipped cell; for boundary cells it is not the geometric centre.
  Row and column are absolute UTM indices, row increasing northward. Polygon
  extent is capped at 100 km per side for grid generation: area alone would
  permit a continent-wide strip where UTM distortion makes cells far from the
  central meridian nothing like the stated resolution. Slightly edited areas
  crossing a UTM zone boundary produce non-comparable grids; that is inherent
  to the centroid-zone choice.
- `resolution_meters` is the display grid spacing for synthetic variation. It is
  not the resolution of the underlying public weather data, which is coarser. The
  API documentation and the UI legend both say this in plain words.
- Limits that protect the worker: maximum cells per analysis (default 10000),
  resolution between 100 and 1000 metres, date range at most 92 days. Requests
  beyond a limit fail at submission with a validation error naming the limit, not
  inside the worker after minutes of computation.
- Spatial queries (areas containing a point, cells within an area) use PostGIS
  predicates with the GiST index. Loading all geometries into Python to filter
  them is not acceptable once a table can grow.

## Data provider design

All weather data enters through the `WeatherDataProvider` protocol in
`integrations/weather/provider.py`. The protocol defines one operation: given
grid cell centres and a date range, return one normalised temperature summary
per cell (hourly temperature at 2 metres aggregated to mean/min/max, Celsius,
UTC) with provenance. No vendor field names cross the boundary. Additional
variables join the normalised set only when a feature needs them.

Implementations:

- **OpenMeteoProvider** calls the Open-Meteo Historical Weather API. It owns the
  HTTP client, timeouts, retry-with-backoff on transient failures, and translation
  of Open-Meteo responses and errors into internal types. The provider requests
  UTC and Celsius explicitly and validates the returned series against the
  requested window, units, and plausible range before summarising; a partial
  or shifted series fails as a provider error instead of being presented as
  full-range real data. Future dates are rejected as validation errors before
  any provider call. Attribution text required by the data licence travels
  with the provenance.
- **SyntheticWeatherProvider** generates deterministic values from a seed. Same
  seed and same inputs produce identical output, in tests and in production. It
  exists for demonstration, development without network access, and reproducible
  tests.
- **HybridWeatherProvider** composes the two: real observations as the baseline, with
  seeded synthetic spatial variation applied per grid cell to model fine-grained
  differences the public data cannot resolve. This is the default mode. If
  Open-Meteo is unavailable, hybrid fails with the provider error; there is no
  silent synthetic fallback, because quietly replacing real data with modelled
  data would break the honesty rule. A labelled fallback can be added later if
  a demo needs one.

Provenance is recorded on every analysis and returned by the API: provider name,
dataset or model, retrieval timestamp, requested date range, data mode (`real`,
`synthetic`, or `hybrid`), synthetic seed and generator version when applicable,
attribution, source spatial resolution (the ERA5 archive grid, 25 km, for
real/hybrid; the analysis resolution for synthetic), the hourly observation
count summarised per cell, and whether the real baseline came from the Redis
cache. On a cache hit the retrieval timestamp is the original fetch time,
stored with the cached summary, not the cache read time. Before persisting,
the service asserts every cell shares one provenance matching the analysis
mode and dates, so stored provenance cannot mislabel some cells. Provenance is persisted on the analysis row
as JSONB and returned with the results. A result without provenance is not a
finished result.

Synthetic labelling is an architectural rule, not a copywriting choice. The data
mode is a field in the API response, the legend in the UI states which parts are
modelled, and exports carry the same field. No code path presents synthetic values
as measurements.

Adding a provider means implementing the protocol and registering it in the
weather factory (`integrations/weather/factory.py`), which the analysis
composition root calls with the mode the analysis was submitted with; the
configured provider is only the default for submissions that do not choose a
mode. Services do not change. A provider that cannot honour the normalised
contract does not get added until it can.

The archive lags real time. Verified live on 2026-12-28: ERA5 was complete
through 2026-12-22 (six days earlier) for Lagos, returned the snapped grid
point 6.5, 3.5 for a 6.5, 3.39 request, and returned nulls for later days.
Real/hybrid submissions with an end date inside `OPEN_METEO_ARCHIVE_LAG_DAYS`
(default 6) are rejected at submission with the latest available date named,
instead of failing asynchronously as incomplete data.

## Caching rules

- The weather cache holds the Open-Meteo baseline series summary only,
  cache-aside in Redis, with a 90-day default TTL
  (`WEATHER_CACHE_TTL_SECONDS`). Synthetic offsets are deterministic,
  recomputed per analysis, and never cached as if they were measurements.
  Cache hits and the original retrieval time are recorded in provenance.
  Reads validate the stored payload strictly (types, finiteness, plausible
  range, ordering, observation count for the range, retrieval timestamp);
  a corrupt entry is deleted and treated as a miss.
- Cache only what is expensive and safe to be briefly stale: provider responses for
  identical region and date range, and read-heavy reference data. User-owned
  mutable data (areas, rules, alerts) is read from Postgres; it is fast enough and
  correctness matters more than shaving milliseconds.
- Cache-aside pattern: check Redis, on miss load from the source, store with a TTL,
  return. Every cache entry has a TTL; there are no immortal keys. Provider
  responses for historical date ranges are effectively immutable and get a long
  TTL. Anything derived from user data gets a short TTL or no cache.
- Cache keys are namespaced and versioned:
  `heatscope:v1:weather:<model>:<base-url hash>:<lat 4dp>:<lon 4dp>:<start>:<end>`,
  with negative zero normalised so the same centroid keys identically across
  the equator and prime meridian. The base URL hash keeps a repointed
  provider from reading another source's baseline. Changing the cached shape
  means bumping the version segment, not hoping old entries expire before
  they are read.
- The cache is an optimisation, never a dependency. Redis being down degrades
  performance and rate limiting; it must not take the API down. Cache reads fail
  open to the source.
- Invalidation is by TTL or explicit delete on the write that changes the data.
  There is no background cache warming in v1.

## Observability

### Logging

- Structured JSON logs to stdout, one event per line. Fields on request logs:
  `timestamp`, `level`, `event`, `request_id`, `method`, `path`, `status`,
  `duration_ms`, `user_id` when authenticated.
- Fields on job logs: `analysis_id`, `stage`, `attempt`, `duration_ms`, and
  `error_code` on failure. A job's full history must be reconstructable by
  filtering on `analysis_id`.
- Log events, not prose. Event names are stable snake_case strings
  (`analysis_completed`, `provider_request_failed`), so they can be counted and
  alerted on later. Variable data goes in fields, not interpolated into messages.
- Never logged: passwords, tokens, API keys, `Authorization` or `Cookie` headers,
  full request bodies, email addresses at info level. When in doubt, leave it out;
  logs are retained longer than the debugging session that wanted them.
- Log level from settings. Production runs at info. Debug logging that includes
  query parameters or payloads does not ship enabled.

### Health and readiness

- `GET /healthz` is liveness: the process is up and can answer. It checks nothing
  external and returns `{ "ok": true }` with 200. It exists for container
  orchestrators to decide whether to restart the process, so it must not fail
  because a dependency is down.
- `GET /readyz` is readiness: 200 only when the database answers a trivial query
  and Redis answers a ping, each with a short timeout. The body names each check
  and its status. It exists for load balancers to decide whether to send traffic.
- A new external dependency adds a readiness check in the same PR that introduces
  the dependency. An unmonitored dependency is an outage nobody can see.
- `/metrics` (Prometheus) is deferred until public deployment, as recorded in
  CI_AND_HOOKS.md. Until then, structured logs and readiness checks are the
  observability surface.

### Audit

Security-relevant actions are audit-logged with actor, action, target, timestamp,
and request ID: API key creation and revocation, role changes, password changes,
and account deletion. Audit records are append-only; application code never updates
or deletes them.

## Frontend architecture

- Angular with standalone components. No NgModules for new code.
- Feature folders under `src/app/features/` mirror backend modules. A feature owns
  its routes, components, and feature-local services. Features do not import from
  each other; shared needs move to `core/` or `shared/`.
- `core/` holds application-wide singletons: the auth service, HTTP interceptors
  (attach access token, handle 401 by attempting one refresh, attach request ID),
  and route guards. Guards are a UX convenience; the API enforces authorization
  regardless of what the UI shows.
- State: Signals for component and feature-local state. RxJS for streams that are
  genuinely streams: HTTP, job status polling, map events. Analysis polling
  schedules the next request only after the previous response, backs off after
  transient failures, and stops on terminal job states, permanent failures, and
  component teardown; a leaked interval polling forever is a bug the tests
  should catch.
- API access goes through typed services in `core/` using the generated types in
  `src/app/api/generated/`, generated from the committed OpenAPI snapshot at
  `src/app/api/openapi.json` (`npm run generate:api` in `frontend/`; CI checks
  both the snapshot against the backend and the types against the snapshot).
  Components do not call `HttpClient` directly and do not construct URLs by
  string concatenation outside the API layer. The monitoring feature folder
  owns rule management and the alerts view.
- The access token lives in memory only, never in localStorage or sessionStorage.
  The refresh token is an HttpOnly cookie the JavaScript cannot read. On page
  reload, the app calls the refresh endpoint to restore the session. Cookie-
  mutating auth calls are serialised across tabs with the Web Locks API where
  available, so two tabs cannot present the same single-use refresh token;
  browsers without Web Locks fall back to per-tab single-flight. A session epoch
  drops stale login, logout, and refresh completions. Only a definitive 401/403
  refresh failure clears the session; transient network, 429, and 5xx failures
  preserve it. BroadcastChannel syncs login/logout state between tabs without
  sending tokens.
- Maps use Leaflet. GeoJSON layers render analysis cells; the legend always states
  the data mode, the heat thresholds recorded with the analysis, and that cell
  values include modelled variation when the mode is hybrid or synthetic. Map
  components own their Leaflet instance lifecycle, recreate it when their
  container element is replaced, and remove it on teardown.
- Charts use ECharts, wrapped in components that take data as inputs. Chart
  configuration does not leak into feature services.

## Data and schema rules

- Alembic migrations are the only way schema changes. Every model change ships with
  a migration in the same PR, and the migration is reviewed like code, including
  its downgrade where one is feasible.
- Primary keys are UUIDs generated by the application. Public IDs are the same
  UUIDs; there are no sequential IDs to leak or enumerate.
- Every table has `created_at` and `updated_at` in UTC. Timestamps are stored as
  `timestamptz` and serialised as ISO 8601 UTC.
- Foreign keys declare delete behaviour explicitly (`CASCADE` for owned children
  such as analysis cells, `RESTRICT` where deletion must be a deliberate act).
  Relying on database defaults is not allowed because the intent must be readable
  in the migration.
- Indexes: GiST on every geometry column, btree on foreign keys and on
  `(owner_id, created_at)` for user-owned lists (deferred for areas, which
  currently index `owner_id` only; the composite lands with the per-user
  area quota), unique index for alert
  deduplication, unique index on `(owner_id, idempotency_key)` for analyses where
  the key is present. A new query pattern on a growing table ships with its index
  in the same PR.
- JSONB is for genuinely schemaless payloads: provenance and analysis
  configuration. Data that is filtered, joined, or constrained gets real columns.
  Analysis cells are rows, not a JSON blob, because they are queried spatially.
- Ownership is a column (`owner_id`) on every user-owned table, and every
  repository query for user-owned data filters by it. There is no code path that
  loads a user-owned record by ID alone without the owner check in the service.

## Configuration and environments

- Settings are defined and validated in `core/config.py` with Pydantic. Startup
  fails fast on missing or invalid configuration. `os.environ` is read nowhere
  else; lint enforces this.
- `.env.example` lists every variable with a safe placeholder and a comment.
  Adding a variable updates the settings class, `.env.example`, and ENVIRONMENT.md
  in the same PR.
- Environment-specific behaviour (CORS origins, cookie flags, log level, error
  detail) is driven by settings values, not by `if environment ==` branches
  scattered through the code. The composition root reads settings and wires
  accordingly.
- Tests run against a separate test database with migrations applied. Test
  configuration must never be able to point at production data; the test
  settings and the integration fixtures refuse a database whose name does
  not end in `_test`.

## Architecture checklist for a PR

- New code sits in the correct module and layer, with files following the module
  grammar.
- No boundary crossed: no framework types in services, no queries outside
  repositories, no vendor types outside integrations, no cross-module internals.
- New external dependency has a protocol, timeouts, error mapping, and a readiness
  check.
- New job or scheduled work is idempotent and safe to retry.
- Schema changes ship with a migration and needed indexes.
- Provenance and synthetic labelling preserved for any new data path.
- This document updated if the change alters structure, order, or a rule.
