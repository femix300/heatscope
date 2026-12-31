# Testing

Test behaviour and contracts, not implementation details. A test that breaks when
code is refactored without changing behaviour is a bad test and gets rewritten, not
worked around.

## The pyramid and proportions

Rough proportions by test count, as a guide for where effort goes:

| Layer | Share | Runs against | Speed target |
| --- | --- | --- | --- |
| Unit | about 70 percent | Fakes, no I/O | Full suite under 30 seconds |
| Integration | about 25 percent | Real PostGIS, app factory, stubbed providers | Full suite under 3 minutes |
| End to end | about 5 percent | Full stack via Docker Compose | One journey, under 2 minutes |

If a behaviour can be tested at a lower layer, it is tested there. Integration tests
exist to prove wiring, persistence, and HTTP contracts; they do not re-test every
business rule the unit tests already cover. End-to-end tests prove the core user
journey works assembled; they do not enumerate edge cases.

## What belongs where

Unit tests (`backend/tests/unit/`):

- Service business rules, with fake repositories and fake integrations.
- Pure calculation logic: grid generation, heat classification thresholds, synthetic
  variation determinism, statistics, geometry validation rules that do not need
  PostGIS.
- Schema validation edge cases, error-code mapping, pagination maths, config parsing.
- Anything that must be fast and deterministic and needs no database, network, or
  broker.

Integration tests (`backend/tests/integration/`):

- HTTP contract: status codes, envelope shape, error codes, field-level validation
  details, pagination meta.
- Persistence: rows actually written, constraints enforced, migrations applied,
  geometry stored and queried through PostGIS, GiST-backed queries returning the
  right rows.
- Auth and ownership through the real middleware and dependency chain: 401 without
  credentials, 403 where role is insufficient, cross-user access blocked.
- Job lifecycle against the database: state transitions, retry recording,
  idempotency, alert deduplication constraints.
- Repository queries whose correctness depends on SQL or PostGIS behaviour.

End-to-end tests (Playwright, `frontend/e2e/`):

- The one core journey: register and log in, draw an area, submit an analysis,
  observe queued to succeeded, and view the heatmap, statistics, and provenance.
  The journey submits a synthetic analysis so it is deterministic without the
  archive provider, and asserts the synthetic labelling is visible. The journey
  also creates a monitoring rule, evaluates it, and sees its alert. No manual
  database edits at any point; if the journey needs one, that is a product bug.
- Additional e2e tests only for flows that cannot be proven at lower layers, added
  deliberately and reviewed for runtime cost.

## Unit tests and the fake repository pattern

pytest. Services are constructed with hand-written fakes that implement the same
protocol as the real repository. No mocking-framework magic: fakes are small classes
with real behaviour over in-memory data, so tests assert outcomes, not call counts.

```python
class FakeMonitoringRuleRepository:
    def __init__(self) -> None:
        self.rules: dict[UUID, MonitoringRule] = {}

    async def create(self, rule: MonitoringRule) -> MonitoringRule:
        self.rules[rule.id] = rule
        return rule

    async def get_by_id_for_owner(
        self, rule_id: UUID, owner_id: UUID
    ) -> MonitoringRule | None:
        rule = self.rules.get(rule_id)
        if rule is None or rule.owner_id != owner_id:
            return None
        return rule
```

Rules for fakes:

- A fake lives in the test tree, shared via fixtures when more than one test module
  needs it, and implements the full protocol. If the protocol gains a method, the
  fake gains it in the same PR; mypy strict over the tests enforces this.
- Fakes record state, not interactions. Assert on resulting state and return values,
  not on whether a method was called, except where the call itself is the behaviour
  (for example, that a task was enqueued exactly once).
- Time is injected. Services that depend on the current time take a clock; tests pass
  a fixed clock. Tests never sleep and never depend on wall-clock time.
- Randomness is seeded. Synthetic data generation takes an explicit seed, and tests
  assert reproducibility: same seed, same output, byte for byte where applicable.
- External providers are faked at the interface with recorded response shapes,
  including failure shapes: timeout, provider 5xx, malformed payload.

## Integration tests and the test database

- Integration tests run against a real PostgreSQL with PostGIS, provided by a Docker
  Compose service locally and a service container in CI. SQLite is not a substitute:
  geometry types, constraints, and query behaviour differ, and those differences are
  exactly what integration tests exist to catch.
- The test database is separate, named for testing, and reached through a dedicated
  test database URL. A guard in the test setup parses the URL and refuses to
  run unless the database name ends in `_test` (a name like `latest` is
  rejected), checked again immediately before tables are truncated. Tests
  must never point at development or production data.
- The suite is hermetic against the shell environment: the root conftest
  removes exported settings variables and ignores any developer `.env`
  before the app is imported, and the settings fixture pins every field
  explicitly. The one exported value honoured is `TEST_DATABASE_URL`, for
  the integration database location, subject to the guard above.
- Schema comes from Alembic migrations applied to the test database, the same path
  production uses. If migrations and models disagree, integration tests fail, which
  is the point.
- Isolation: each test runs in a transaction that is rolled back, or against tables
  truncated between tests where transaction rollback cannot cover the behaviour
  (for example, code that commits internally). Tests create their own data through
  factories; no test depends on data created by another test, and test order never
  matters. The suite must pass under randomised ordering.
- HTTP calls go through httpx against the app factory with test settings and faked
  external providers. The Celery broker is not required: task functions are invoked
  directly or through eager mode with the same assertions on database state.
- Assertions cover the contract: status code, `success` flag, data shape, error code,
  pagination meta, and the persistence effect verified by querying the database, not
  by trusting the response alone.

## Deterministic data and factories

- Test data is built by factory functions with sensible defaults and explicit
  overrides: `make_user()`, `make_area(owner=...)`, `make_polygon(...)`. Copying large
  object literals between tests is banned; when a shape changes, one factory changes.
- Factories produce valid data by default. A test for invalid input overrides exactly
  the field under test, so the failure cause is unambiguous.
- Geometry fixtures are real, named shapes with known properties: a small square near
  a known coordinate, a polygon with a hole, a self-intersecting polygon, a polygon
  over the vertex limit. Coordinates in fixtures are documented by their names, not
  by comments narrating each test.
- Seeded synthetic data in tests uses fixed seeds recorded in the test, so failures
  reproduce exactly.
- No test reads the network, the real clock, or unseeded randomness. A test that
  passes only on certain days or in certain timezones is a defect in the test.

## Must-test lists

These are minimums per area. New behaviour in an area extends its list in the same PR.

Authentication and sessions:

- Register with a valid email and password succeeds; duplicate email is a conflict,
  not a 500; email normalisation (case, surrounding whitespace) is applied.
- Weak passwords are rejected per the rules in `SECURITY.md`; the response does not
  reveal which specific rule failed beyond field-level guidance.
- Login with correct credentials returns an access token and sets the refresh
  cookie with the correct flags; wrong password and unknown email return the same
  generic error.
- Refresh rotates the refresh token; reusing a rotated-out token is rejected and
  revokes the session family.
- Logout invalidates the refresh token; the access token expires on schedule and an
  expired token returns 401.
- Password hashes, refresh token values, and internal fields never appear in any
  response body.

Authorization and ownership:

- Every protected endpoint returns 401 without credentials.
- Cross-user access to areas, analyses, monitoring rules, alerts, and API keys is
  blocked on read, update, and delete, and does not reveal whether the resource
  exists.
- Admin-only endpoints return 403 for regular users.
- Creating a child resource against another user's parent (a monitoring rule on
  someone else's area) is rejected.

Geometry and areas:

- Valid GeoJSON polygons are accepted and stored with SRID 4326; longitude-first
  coordinate order is preserved on round-trip.
- Invalid geometry is rejected with `INVALID_GEOMETRY`: self-intersecting rings,
  unclosed rings, empty geometry, wrong geometry type, coordinates out of range.
- Polygons over the vertex limit or area limit are rejected; polygons at the limit
  are accepted.
- Grid generation produces the expected cell count for a known polygon and
  resolution, and cells are returned in WGS84.

Analyses and the job lifecycle:

- Submission returns 202 with a job ID and persists a queued job row before any
  processing happens.
- Lifecycle transitions are recorded in order: queued, running, succeeded or failed,
  with timestamps, stage, and retry count.
- The same idempotency key submitted twice creates one analysis and returns the same
  job, including after the configured default mode changes; the same key with a
  different payload conflicts, and a different key creates a second analysis.
- The per-user concurrent quota, the 1940 start-date bound, attempt fencing,
  area-weighted statistics, and provenance uniformity are covered at the
  service layer; cached-baseline validation has its own unit tests with a
  fake Redis client.
- Provider failure marks the job failed or schedules a retry per policy, records a
  safe error code, and never leaves a job stuck in running.
- Duplicate task delivery and automatic retries do not duplicate result cells; the conditional claim decides which delivery runs.
- Results contain summary statistics, heat classification, GeoJSON cells, and full
  provenance: source, dataset, retrieval time, resolution, real/synthetic/hybrid
  flag, synthetic seed and version where applicable.
- Synthetic results are labelled synthetic in every response shape that carries them.

Monitoring and alerts:

- Rule CRUD is owner-scoped; creating or moving a rule onto another user's area
  returns 404, and validation covers threshold, window, resolution, cooldown,
  metric, operator, and data mode bounds.
- A rule whose threshold is breached creates an alert with the observed value,
  threshold snapshot, evaluation window, message, and provenance recorded, with
  synthetic content labelled.
- The same rule evaluated twice for the same window produces exactly one alert
  and reports `duplicate_window`; real/hybrid windows end outside the archive
  lag and synthetic windows end today.
- Inactive rules are not evaluated on schedule and manual evaluation returns
  409 `INVALID_STATE`; deleting an area cascades its rules and alerts and the
  scheduled run does not error.
- Cooldown suppresses a continuing breach in a new window, while a condition
  that cleared and breaches again alerts inside the cooldown.
- One rule failing during a scheduled run does not fail the other rules.
- The active-rule cap binds on create and activation; scheduled runs are
  batch-capped, least-recently-evaluated first, overlap-locked, and re-raise
  the Celery soft time limit instead of swallowing it.
- A rule edited, paused, or deleted during evaluation is not persisted over;
  cooldown reads fresh state under the final row lock, and changing area,
  data mode, or resolution is a new alert identity.
- Grid feasibility is rejected at rule create/update, no-body action
  endpoints reject bodies, and the manual evaluate rate-limit bucket counts
  before validation.
- Marking alerts read, individually and in bulk, affects only the owner's
  alerts; single mark-read is idempotent and unread counts stay owner-scoped.

API keys:

- Creation returns the raw key exactly once; only the hash is stored; list responses
  never contain the raw key or hash.
- A valid key authenticates; a revoked, expired, or malformed key returns 401.
- Keys are scoped to their owner and cannot access another user's resources.

Providers and integrations:

- Open-Meteo responses are normalised correctly, including timezone conversion to UTC.
- Provider timeout, 5xx, and malformed payloads map to typed errors with safe codes,
  and retries respect the configured bounds.
- Hybrid data records which parts are real and which are synthetic.

## Frontend tests

- Unit tests cover: auth guard redirects, cross-tab refresh locking, session-epoch
  races, transient versus definitive refresh failures, logout failure surfacing,
  login and registration form validation, server error mapping to form fields,
  analysis polling slow responses, backoff, permanent failures, stop on terminal
  state, and teardown on destroy, map container replacement, out-of-order area
  loads, empty-page pagination recovery, heatmap layer construction from GeoJSON,
  recorded heat thresholds, chart data shaping, monitoring rule form behaviour,
  alert list rendering and mark-read flows.
- Component tests assert rendered behaviour and user-visible states (loading, empty,
  error, synthetic-data labelling), not internal implementation details.
- API interaction in unit tests uses the generated client types with stubbed
  responses in the real envelope shape, including error envelopes.
- The Playwright journey described above runs against the full Compose stack in CI
  weekly and on manual workflow dispatch, and always before a release. It does
  not run on every pull request. A broken journey blocks release.

## Coverage expectations

- Coverage is a signal, not a target to game. There is no vanity threshold that
  encourages asserting nothing in many places.
- Working expectations: service-layer business logic is covered near-completely,
  including error paths; routers and repositories are covered through integration
  tests; generated code and migration files are excluded from measurement.
- A PR that adds behaviour without tests, or that drops coverage in the area it
  touches, is not ready. Untested error paths are called out in self-review.
- Coverage reports are produced in CI and read when they move unexpectedly, not
  chased line by line.

## Naming and style

- Test names state behaviour: `test_oversized_polygon_is_rejected`,
  `test_refresh_token_reuse_revokes_session`, not `test_area_2` or `test_login`.
- One behaviour per test. Arrange, act, assert, without comments narrating the steps.
- Test files mirror the module structure:
  `tests/unit/monitoring/test_monitoring_service.py`,
  `tests/integration/monitoring/test_monitoring_api.py`.
- Tests follow the same style rules as production code in `CODING_STANDARDS.md`: no
  emojis, sparse comments, specific names, no placeholder tests that assert nothing.
  A skipped test without a linked issue and a reason does not merge.

## Flaky test policy

- A flaky test is a defect, treated with the same priority as a failing test in the
  area it covers. It is fixed or removed; it is never retried into silence, and CI
  retry-on-failure settings are not used to mask flakiness.
- Common causes are addressed at the root: wall-clock dependence, unseeded
  randomness, shared mutable state, order dependence, real network calls, sleeps
  instead of condition waits.
- If a test flakes in CI, the PR that surfaced it does not merge on a green re-run
  alone; the flake is reproduced, understood, and fixed, or the test is removed with
  the reason recorded in the PR.

## Commands

Run from the repository root unless stated. These are the commands the PR test plan
names, with results.

```bash
# Backend unit tests (fast, no services required)
cd backend && uv run pytest tests/unit

# Backend integration tests (test PostGIS via Compose)
docker compose up -d db-test
cd backend && uv run pytest tests/integration

# Full backend suite
cd backend && uv run pytest

# Lint and typecheck
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests

# Frontend unit tests, lint, typecheck, build
cd frontend && npm test
cd frontend && npm run lint && npm run format:check && npm run typecheck
cd frontend && npm run build && npm run check:api

# End-to-end journey (full stack)
docker compose up -d db redis
docker compose run --rm api alembic upgrade head
docker compose up -d api worker beat frontend
cd frontend && npx playwright install chromium && npm run e2e
```

## CI mapping

GitHub Actions runs, on every PR and push to main:

1. Backend unit tests, Ruff, mypy strict.
2. Backend integration tests against a PostGIS service container, schema applied
   through Alembic migrations.
3. Frontend unit tests, ESLint, Prettier check, strict typecheck, production build.
4. Gitleaks secret scan, emoji and branch-name checks, Docker Compose build.
5. Playwright journey weekly and on manual dispatch; always before tagging a
   release.

CI must be green before merge. Tests pass locally before pushing; discovering a
failure first in CI means the local run was skipped, and that is called out in
self-review.
