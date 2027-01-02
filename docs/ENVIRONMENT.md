# Environment and Configuration

Configuration is code. It is declared, typed, validated, documented, and reviewed
with the same discipline as any other module. A variable that exists in one place
(the settings schema, `.env.example`, this file, or a deployment) and not the others
is a bug.

## Single source of truth

- All backend environment variables are declared in
  `backend/app/core/config.py` as a Pydantic settings model. Application code imports
  the settings object. `os.environ` and `os.getenv` anywhere else fail lint.
- The frontend reads build-time configuration only through Angular environment files
  generated from the variables in the frontend section below. Frontend variables are
  public by definition: anything shipped to the browser is visible to anyone. No
  secret ever goes in a frontend variable.
- `.env.example` at the repository root lists every variable with a safe placeholder
  value and a one-line comment. It is the file a new contributor copies to `.env`.
  Real `.env` files are gitignored and never committed, pasted into chat, attached
  to issues, or included in screenshots.
- Adding, renaming, or removing a variable requires updating, in the same PR:
  1. the settings schema in `core/config.py`,
  2. `.env.example`,
  3. the catalogue in this file,
  4. `docker-compose.yml` if a service consumes it,
  5. the PR description risk section, stating what deployers must set.

## Validation and fail-fast rules

- Invalid or missing configuration fails at process startup with a message naming
  the variable and the problem. It never fails later at first use, and it never
  falls back silently to a guessed value.
- Defaults are allowed only for safe, non-secret values (ports, limits, timeouts,
  log level in development). Secrets, database URLs in production, and allowed
  origins in production have no defaults.
- Types are real types, not strings parsed later in the codebase: URLs are validated
  as URLs, ports and limits as bounded integers, durations as integer seconds,
  booleans as booleans, origin lists as parsed lists. Code never re-parses a raw
  string setting.
- Cross-field rules are validated in the settings model, for example:
  - production requires secure cookies and a non-empty CORS allowlist with no
    wildcard entry;
  - test environment requires a test database name (see per-environment rules);
  - storage variables for S3 are required only when `STORAGE_BACKEND=s3`;
  - email variables are required only when `EMAIL_ENABLED=true`.
- Unknown variables in `.env` are ignored by the loader but are still a review
  finding: either the variable is declared and documented, or it is removed. Dead
  configuration is drift.

## Naming conventions

- SCREAMING_SNAKE_CASE, grouped by concern, prefixed by the concern where ambiguity
  is possible (`JWT_`, `CELERY_`, `RATE_LIMIT_`, `WEATHER_`).
- Durations carry their unit in the name: `_SECONDS`, `_MINUTES`, `_DAYS`. Sizes
  carry theirs: `_BYTES`, `_MB`, `_KM2`, `_METERS`. A bare number with an implied
  unit is not acceptable.
- Booleans read as statements: `EMAIL_ENABLED`, `COOKIE_SECURE`, not `EMAIL_FLAG`.
- One variable, one meaning. Do not pack multiple settings into one comma string
  except for genuine lists (CORS origins), which the settings model parses and
  validates element by element.

## Variable catalogue

"Required" means the process refuses to start without it in that environment.
Placeholders below are the values used in `.env.example`; they are safe to commit
because they are not real credentials.

### Server

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `APP_ENV` | Required, no default | `development` | One of `development`, `test`, `production`. Drives the per-environment rules below. |
| `APP_NAME` | Default `heatscope` | `heatscope` | Used in logs and OpenAPI title. Not user-facing copy. |
| `HOST` | Default `0.0.0.0` | `0.0.0.0` | Bind address inside the container. |
| `PORT` | Default `8000` | `8000` | API port. Validated 1-65535. |
| `API_V1_PREFIX` | Default `/api/v1` | `/api/v1` | Changing this is a breaking API change; see API_CONVENTIONS.md. |
| `REQUEST_BODY_LIMIT_BYTES` | Default `1048576` | `1048576` | JSON body cap (1 MB). Uploads use their own limits. |
| `TRUSTED_PROXY_COUNT` | Default `0` | `0` | Set only behind a known reverse proxy. Wrong values break rate limiting and client IPs. |

### Database and PostGIS

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `DATABASE_URL` | Required | `postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope` | SQLAlchemy async URL. Managed-provider `postgres://` and `postgresql://` URLs are normalised to `postgresql+asyncpg://` at startup. Credentials in the placeholder are local-only and must not be reused anywhere real. |
| `TEST_DATABASE_URL` | Required in test | `postgresql+asyncpg://heatscope:heatscope@localhost:5432/heatscope_test` | Separate database. The test suite refuses to run if this resolves to the same database as `DATABASE_URL`. |
| `DATABASE_POOL_SIZE` | Default `5` | `5` | Per-process pool. Worker and API each have their own. |
| `DATABASE_MAX_OVERFLOW` | Default `10` | `10` | Bounded; unbounded pools hide leaks. |
| `DATABASE_POOL_TIMEOUT_SECONDS` | Default `30` | `30` | Fail rather than queue forever. |
| `DATABASE_ECHO_SQL` | Default `false` | `false` | Development debugging only. Must be `false` in production; settings validation enforces this. |

PostGIS is part of the database image and migrations, not a separate service or
variable. If a setting appears to need a PostGIS toggle, the design is wrong.

### Redis and Celery

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `REDIS_URL` | Required | `redis://localhost:6379/0` | Broker and cache. Postgres remains the source of truth for job status. |
| `CELERY_BROKER_URL` | Default: value of `REDIS_URL` | `redis://localhost:6379/0` | Override only if broker and cache are split. |
| `CELERY_RESULT_BACKEND` | Default: value of `REDIS_URL` | `redis://localhost:6379/1` | Task results are operational data, never the record of truth. |
| `CELERY_TASK_TIME_LIMIT_SECONDS` | Default `600` | `600` | Hard limit. A task hitting it is a bug or an oversized input, not a reason to raise the limit silently. |
| `CELERY_TASK_SOFT_TIME_LIMIT_SECONDS` | Default `540` | `540` | Soft limit must be lower than the hard limit and must exceed the worst-case provider fetch ((`OPEN_METEO_MAX_RETRIES` + 1) x `OPEN_METEO_TIMEOUT_SECONDS` plus retry backoff) by more than 120 seconds; both validated at startup. |
| `CELERY_WORKER_CONCURRENCY` | Default `2` | `2` | Geospatial work is CPU-bound; more processes than cores does not help. |
| `ANALYSIS_MAX_RETRIES` | Default `3` | `3` | Bounded retries with backoff for transient provider failures only. |
| `MONITORING_EVALUATION_INTERVAL_MINUTES` | Default `60`, 5 to 10080 | `60` | Celery Beat schedule for evaluating active monitoring rules. Scheduled work only runs while the worker and Beat are awake. |
| `MONITORING_EVALUATION_BATCH_SIZE` | Default `50`, 1 to 50 | `50` | Active rules evaluated per scheduled run, least-recently-evaluated first, so a cap rotates instead of starving the tail. |
| `MONITORING_MAX_ACTIVE_RULES_PER_USER` | Default `20`, 1 to 20 | `20` | Active monitoring rules per user; creating or activating beyond it returns 409 `LIMIT_EXCEEDED`. Inactive rules are uncapped. |
| `ALERT_COOLDOWN_MINUTES` | Default `360`, 0 to 10080 | `360` | Default per-rule cooldown when a rule is created without `cooldownMinutes`: a continuing breach in a new window does not alert again until this gap since the last alert has passed, unless the condition cleared in between. |

### Auth, JWT, and cookies

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `JWT_SECRET_KEY` | Required, no default | `replace-with-a-generated-secret-value` | Minimum 32 characters with an entropy check (at least 16 distinct characters, per-character entropy floor), so a repeated or typed secret fails startup. The placeholder passes in development only and is rejected in production. Signing key for access tokens. |
| `JWT_ALGORITHM` | Default `HS256`, only accepted value | `HS256` | Pinned by the settings type; any other value fails startup. Changing algorithm is a code change with security review, not a deployment knob. |
| `JWT_ISSUER` | Default `heatscope` | `heatscope` | Verified on every protected request. |
| `JWT_AUDIENCE` | Default `heatscope-api` | `heatscope-api` | Verified on every protected request. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Default `15`, maximum `15` | `15` | Short-lived by design; config may shorten the lifetime, never lengthen it past the canonical 15 minutes. Access tokens live in frontend memory only. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Default `7`, maximum `7` | `7` | Refresh tokens rotate on use and are stored hashed server-side. The 7-day ceiling is canonical; config may only shorten it. |
| `REFRESH_COOKIE_NAME` | Default `heatscope_refresh` | `heatscope_refresh` | HttpOnly cookie. Never read by frontend JavaScript. |
| `COOKIE_SECURE` | Default `false` in development, required `true` in production | `false` | Settings validation rejects production with `false`. |
| `COOKIE_SAMESITE` | Default `lax` | `lax` | One of `lax`, `strict`, `none`. `none` requires `COOKIE_SECURE=true`; validated. |
| `COOKIE_DOMAIN` | Optional, no default | (unset) | Set only when API and frontend are on sibling subdomains in deployment. |
| `API_KEYS_MAX_ACTIVE_PER_USER` | Default `10`, 1 to 50 | `10` | Active API keys per user; creating beyond it returns 409 `LIMIT_EXCEEDED`. Expired and revoked keys do not count. |
| `PASSWORD_MIN_LENGTH` | Fixed `12`, only accepted value | `12` | Canonical minimum from SECURITY.md, enforced at registration and password change. The settings field, request schema, and service share one constant, so deployment config cannot weaken or drift it. Argon2 parameters likewise live in code, not env. |

### CORS

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `CORS_ALLOWED_ORIGINS` | Required in production; default `http://localhost:4200` in development | `http://localhost:4200` | Comma-separated exact origins. Wildcard `*` is rejected by validation in every environment because credentials are used. |
| `CORS_ALLOW_CREDENTIALS` | Default `true` | `true` | Required for the refresh cookie. Turning it off breaks auth; it exists so the choice is explicit, not casual. |

### Rate limits

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `RATE_LIMIT_ENABLED` | Default `true` | `true` | May be disabled in test only. Production with `false` fails validation. CSRF origin checks stay on either way. |
| `RATE_LIMIT_DEFAULT_PER_MINUTE` | Default `300` | `300` | General authenticated bucket, per user. |
| `RATE_LIMIT_UNAUTHENTICATED_PER_MINUTE` | Default `60` | `60` | General unauthenticated bucket, per IP. Refresh and logout also count against it. |
| `RATE_LIMIT_LOGIN_IP_PER_MINUTE` | Default `10` | `10` | Login attempts per IP. The old name `RATE_LIMIT_AUTH_PER_MINUTE` is still accepted as an alias; the new name wins when both are set. |
| `RATE_LIMIT_LOGIN_ACCOUNT_PER_15_MINUTES` | Default `5` | `5` | Login attempts per account, keyed by hashed normalised email. The credential-stuffing control. |
| `RATE_LIMIT_REGISTER_PER_HOUR` | Default `10` | `10` | Registrations per IP, in a bucket separate from login. |
| `RATE_LIMIT_REFRESH_PER_HOUR` | Default `30` | `30` | Refresh attempts per presented refresh token (hashed). |
| `RATE_LIMIT_ANALYSIS_SUBMIT_PER_HOUR` | Default `20` | `20` | Analysis submission is the expensive operation; enforced per user on `POST /api/v1/analyses` on top of the general bucket. |
| `RATE_LIMIT_MONITORING_EVALUATE_PER_HOUR` | Default `20`, 1 to 1000 | `20` | Manual monitoring evaluation fetches weather data like a submission; enforced per user on `POST /api/v1/monitoring-rules/{ruleId}/evaluate` on top of the general bucket, counting before route validation. Scheduled evaluation is not rate limited. |
| `RATE_LIMIT_REDIS_TIMEOUT_SECONDS` | Default `1` | `1` | Redis connect and read timeout for the limiter. On timeout or connection failure, limiting falls back to an in-process window per worker. |

### Analysis and geospatial limits

These are configuration, not constants buried in services, because they are the
knobs that protect the worker and the database. Changing a default is a reviewed
decision with a reason in the PR.

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `ANALYSIS_MAX_AREA_KM2` | Default `2500` | `2500` | Polygon area cap, checked before enqueue. |
| `ANALYSIS_MAX_POLYGON_VERTICES` | Default `1000` | `1000` | Vertex cap, total across all rings, checked before enqueue. |
| `ANALYSIS_MAX_DATE_RANGE_DAYS` | Default `92` | `92` | One season. Longer ranges are a product decision, not a config tweak. |
| `ANALYSIS_MIN_RESOLUTION_METERS` | Default `100` | `100` | Synthetic grid spacing floor. Finer grids explode cell counts. Config can tighten canonical limits, never loosen them. |
| `ANALYSIS_MAX_RESOLUTION_METERS` | Default `1000` | `1000` | Synthetic grid spacing ceiling. |
| `ANALYSIS_MAX_GRID_CELLS` | Default `10000` | `10000` | Hard cap computed before processing starts. |
| `ANALYSIS_MAX_CONCURRENT_PER_USER` | Default `3`, 1 to 10 | `3` | Analyses queued or running per user at once; submissions beyond it return 409 `LIMIT_EXCEEDED`. Idempotent replays are exempt. |
| `HEAT_THRESHOLD_MODERATE_C` | Default `30` | `30` | Classification bands: low below moderate, then high, then very high. The thresholds used are recorded in each succeeded analysis statistics. |
| `HEAT_THRESHOLD_HIGH_C` | Default `33` | `33` | Must be greater than the moderate threshold; validated. |
| `HEAT_THRESHOLD_VERY_HIGH_C` | Default `36` | `36` | Must be greater than the high threshold; validated. |

### Weather provider

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `WEATHER_PROVIDER` | Default `hybrid` | `hybrid` | One of `open_meteo`, `synthetic`, `hybrid`. This is only the default for analysis submissions that omit `dataMode`: a synthetic default does not block an explicit `real` or `hybrid` submission, and each analysis records the mode it was submitted with. Monitoring rules always carry their own `dataMode` (schema default `hybrid`) and are not affected by this setting. |
| `OPEN_METEO_BASE_URL` | Default `https://archive-api.open-meteo.com` | `https://archive-api.open-meteo.com` | Historical weather API. No API key required for the free non-commercial tier; attribution is recorded in provenance. |
| `OPEN_METEO_TIMEOUT_SECONDS` | Default `30` | `30` | Per-attempt timeout, capped at 60. Worst case is timeout x (retries + 1) plus backoff, inside the Celery soft limit. |
| `OPEN_METEO_MAX_RETRIES` | Default `3` | `3` | Transient failures only, exponential backoff, capped at 5. |
| `OPEN_METEO_ARCHIVE_LAG_DAYS` | Default `6` | `6` | ERA5 lag verified live 2026-12-28: the archive was complete through 2026-12-22, six days earlier, with later days returning nulls. Real/hybrid submissions with an end date inside the lag are rejected at submission naming the latest available date. |
| `WEATHER_CACHE_TTL_SECONDS` | Default `7776000` (90 days) | `7776000` | Redis cache-aside TTL for the Open-Meteo baseline series summary only, keyed by model, provider base URL hash, rounded centroid, and date range. Historical data is immutable once published. Synthetic offsets are never cached. Cache hits and the original retrieval time are recorded in provenance. |
| `SYNTHETIC_DATA_SEED` | Default `42` | `42` | Deterministic synthetic variation. Recorded in analysis provenance with the synthetic version. |
| `SYNTHETIC_DATA_VERSION` | Default `1` | `1` | Bump when the synthetic generation method changes, so old and new results are distinguishable. |

If a future provider needs an API key, it gets a `*_API_KEY` variable here, required
only when that provider is selected, and is treated as a secret under the rules below.

### Storage and exports

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `STORAGE_BACKEND` | Default `local` | `local` | One of `local`, `s3`. Local first; S3-compatible storage is a later phase. |
| `STORAGE_LOCAL_PATH` | Default `./storage` | `./storage` | Export files in development. Gitignored. |
| `S3_BUCKET` | Required when `STORAGE_BACKEND=s3` | `heatscope-exports` | No default. |
| `S3_ENDPOINT_URL` | Optional | (unset) | For S3-compatible providers. Unset means AWS. |
| `S3_REGION` | Required when `STORAGE_BACKEND=s3` | `eu-west-1` |  |
| `S3_ACCESS_KEY_ID` | Required when `STORAGE_BACKEND=s3` | `replace-with-access-key-id` | Secret. Host/CI secret store in production. |
| `S3_SECRET_ACCESS_KEY` | Required when `STORAGE_BACKEND=s3` | `replace-with-secret-access-key` | Secret. Never committed. |
| `EXPORT_MAX_ROWS` | Default `100000` | `100000` | CSV/JSON export cap. |

### Email (later phase, off by default)

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `EMAIL_ENABLED` | Default `false` | `false` | In-app alerts are v1. Email notifications come later. |
| `EMAIL_FROM_ADDRESS` | Required when enabled | `alerts@example.com` |  |
| `EMAIL_PROVIDER_API_KEY` | Required when enabled | `replace-with-provider-api-key` | Secret. Provider sits behind an interface in `integrations/`. |

### Frontend

Frontend variables are build-time and public. They are documented here so there is
one catalogue. `frontend/scripts/write-environment.mjs` validates them and
generates `frontend/src/environments/environment.production.ts` plus the nginx
configuration whose CSP `connect-src` contains the API origin. Compose passes
them as frontend image build arguments; a host production build reads them from
the shell environment. The static frontend does not read them at runtime, so
changing either value requires a rebuild. Do not commit a locally generated
production environment file for a non-default API origin.

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `FRONTEND_API_BASE_URL` | Default `http://localhost:8000/api/v1` | `http://localhost:8000/api/v1` | Absolute http/https browser-facing API base URL, without credentials, query, or fragment. Must match `API_V1_PREFIX`; its origin is generated into the frontend CSP. |
| `FRONTEND_APP_ENV` | Default `development` in `.env.example`; `production` when unset for a host production build | `development` | Build flavour only. Never used for security decisions. |

### Observability and logging

| Variable | Required / default | Example placeholder | Notes |
| --- | --- | --- | --- |
| `LOG_LEVEL` | Default `INFO` | `INFO` | One of `DEBUG`, `INFO`, `WARNING`, `ERROR`. `DEBUG` in production fails validation. |
| `LOG_FORMAT` | Default `json` in production, `console` in development | `console` | Structured JSON everywhere it matters; console format is a local convenience. |
| `REQUEST_ID_HEADER` | Default `X-Request-Id` | `X-Request-Id` | Propagated into logs and response envelopes. |
| `SLOW_REQUEST_THRESHOLD_MS` | Default `500` | `500` | Requests slower than this log at warning level with duration. Ordinary reads should stay under it locally. |

## Secrets: generation, storage, rotation

- Generate secrets with a real random source, never by typing something memorable:
  `python -c "import secrets; print(secrets.token_urlsafe(48))"` or
  `openssl rand -base64 48`. Minimum 32 characters plus an entropy check
  (distinct-character and per-character entropy floors) that rejects repeated
  or typed values; the settings model enforces both at startup.
- Development secrets live in the local `.env` only. Production and CI secrets live
  in the host or CI secret store. They are never in the repository, chat messages,
  issues, PR descriptions, screenshots, or logs.
- The placeholders in `.env.example` must never be used as real values anywhere,
  including a quick demo deployment. A deployment running on placeholder secrets is
  treated as compromised.
- Rotation: rotating `JWT_SECRET_KEY` invalidates outstanding access tokens (users
  refresh or log in again); schedule it, announce it in the PR or release notes, and
  do it immediately if exposure is suspected. Provider API keys and storage keys are
  rotated at the provider first, then updated in the secret store, then the old key
  is revoked. A secret that has appeared in a commit, log, or chat is rotated, not
  deleted and hoped about. History rewriting does not un-expose a secret.
- gitleaks in CI is the backstop that catches accidents. It is not the control that
  makes committing secrets acceptable.

## Per-environment differences

| Concern | development | test | production |
| --- | --- | --- | --- |
| `APP_ENV` | `development` | `test` | `production` |
| Database | Local Compose PostGIS | `TEST_DATABASE_URL`, separate database, data cleaned between tests | Managed or hosted PostGIS, credentials from secret store |
| CORS origins | `http://localhost:4200` default | Test client origin or none | Exact deployed frontend origin, required, no wildcard |
| Cookies | `COOKIE_SECURE=false` allowed for localhost | Secure flag not asserted | `COOKIE_SECURE=true` required by validation |
| Log format / level | Console, `DEBUG` allowed | `WARNING` or higher, minimal noise | JSON, `INFO` default, `DEBUG` rejected |
| Error detail | Safe messages plus field details | Same contract as production | Safe messages only; no internal detail, ever |
| Rate limiting | On, same limits as production | May be disabled for deterministic tests | On; disabling fails validation |
| Weather provider | `hybrid` or `synthetic` offline | `synthetic` or recorded fakes; no live network in tests | `hybrid` |
| Secrets | Local `.env`, generated per machine | Throwaway values set by CI | Host/CI secret store only |
| SQL echo | Allowed when debugging | Off | Rejected by validation |

Tests never point at production or development data. The suite checks the test
database name before running migrations and aborts if it does not look like a test
database.

## Render free portfolio deployment

`render.yaml` is the source of truth for the free portfolio deployment. It wires
`DATABASE_URL` from Render Postgres, points `REDIS_URL` at the ephemeral Redis
process in the web container, and generates `JWT_SECRET_KEY` on Render; no
secret values are committed. The web
service runs with `APP_ENV=production`, JSON logs, secure cross-site refresh
cookies (`COOKIE_SAMESITE=none`), one trusted proxy hop, small database pools,
and Celery concurrency of one. CORS is restricted to the deployed Vercel
origins plus localhost for local frontend testing.

Render has no free background-worker instance, and a workspace gets one free
Key Value instance. The free deployment therefore runs Celery worker, Beat, and
ephemeral Redis in the web container after migrations. This is a portfolio cost
trade-off, not the production shape: idle spin-down pauses scheduled work,
broker/cache state resets on restart, and free Postgres expires after 30 days.
The current free database was created on 2026-12-30 and expires around
2027-01-29. Before then the owner must choose: `pg_dump` and restore into a
recreated free database, move `DATABASE_URL` to another free PostGIS
provider, or upgrade to paid Render Postgres. Nothing upgrades or bills
automatically.
Postgres remains the source of truth, and the Beat sweeper re-enqueues queued
analyses after a restart. A production deployment splits API, worker, and Beat,
and uses paid database and managed Redis plans with persistence and backups.

## Docker Compose handling

- `docker-compose.yml` reads `.env` for local development and passes variables to
  the `api`, `worker`, and `beat` services from the same source, so the three
  processes cannot drift onto different configuration.
- Compose service names are the hostnames inside the network: the API reaches the
  database at `db:5432` and Redis at `redis:6379` when running in Compose, and at
  `localhost` when running on the host. `.env.example` documents both forms; the
  committed default is the Compose form because Compose is the supported local run.
- Database and Redis ports are published to localhost for local tooling in
  development only. A production compose file, if one is ever used for deployment,
  does not publish them.
- No secret is baked into an image. Images are built from code and lockfiles;
  configuration arrives at container start. An image that needs rebuilding to change
  a setting is misconfigured.
- Health checks in Compose use `/healthz` for the API and the database/Redis native
  checks for infrastructure, matching the readiness contract in ARCHITECTURE.md.

## What never goes in environment variables

- Business data, feature content, or anything a user can change at runtime. That is
  database state.
- Code, SQL, templates, or long text. That is source control.
- Values that differ per user, per area, or per analysis. That is request or domain
  data (heat thresholds as defaults are configuration; a user's alert threshold is a
  monitoring rule in the database).
- Anything that must be auditable when it changes. Environment changes are
  deployments; auditable changes belong in the database with an actor and timestamp.
- A second copy of a value that already has a home. If the frontend needs the API
  prefix, it comes from `FRONTEND_API_BASE_URL`, not from a duplicated constant.

## Adding a variable: checklist

1. It is genuinely configuration (see the section above), not data or code.
2. Name follows the conventions, with units where numeric.
3. Declared in `core/config.py` with type, bounds, and default or required status.
4. Added to `.env.example` with a safe placeholder and one-line comment.
5. Added to the catalogue table in this file.
6. `docker-compose.yml` updated if a service consumes it.
7. Cross-field validation added if it interacts with environment or other variables.
8. PR risk section states what a deployer must set before this code runs.
