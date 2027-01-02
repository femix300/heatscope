# HeatScope

Urban heat intelligence and monitoring platform. A user selects a geographic area,
requests a temperature analysis for a date range, and receives temperature statistics
and a GeoJSON heatmap from an asynchronous processing pipeline. Scheduled
monitoring rules evaluate areas on a schedule and raise in-app alerts when
thresholds are breached.

Live portfolio deployment: [HeatScope dashboard](https://heatscope-beryl.vercel.app)
with the API at [heatscope-api.onrender.com](https://heatscope-api.onrender.com).
The free backend can take a minute to wake after idle time.

Status: Phases 1-6 are merged to `main` and the public deployment has been
verified end to end, including monitoring rule to alert to mark-read.
Phase 7 production readiness adds read-only API keys, CSV/JSON analysis
export, an architecture diagram, and documented database continuity. The backend foundation is in place: configuration, logging,
the response envelope and error catalogue, middleware, database session and
migrations setup, health and readiness endpoints, Celery wiring, Docker Compose, and
CI. Authentication (register, login, refresh rotation, logout) and owner-scoped
areas with GeoJSON polygon validation are implemented under `/api/v1`. The data
layer is in place: Open-Meteo, deterministic synthetic, and hybrid weather
providers with per-cell provenance, grid generation in a projected CRS, and heat
classification. Async temperature analyses are implemented: submit an area and
date range, a Celery worker runs grid generation, the weather provider, and
classification, and results return statistics, provenance, and a GeoJSON
heatmap, and analysis history is listable with status and area filters. The
Angular dashboard is implemented: authentication with refresh-cookie session
restore, Leaflet area drawing, analysis submission with idempotency keys,
status polling, results with a GeoJSON heatmap, charts, statistics, and
provenance, plus monitoring rule management and an alerts view. Monitoring
rules (owner-scoped CRUD, scheduled and manual evaluation over the latest
complete window, database-deduplicated alerts with per-rule cooldown,
unread/read alert flows) are implemented under `/api/v1/monitoring-rules`
and `/api/v1/alerts`, evaluated by Celery Beat. Real and hybrid windows end
outside the archive lag; synthetic windows end today (UTC) and are labelled
synthetic, never presented as live observation.
API keys are read-only: an `X-API-Key` header is accepted only on the
analysis read endpoints and the analysis export, never for writes or key
management. The raw key is shown once at creation; only its SHA-256 hash is
stored. Succeeded analyses export as CSV (with provenance and synthetic
labelling in header rows) or JSON from the analysis page or
`GET /api/v1/analyses/{analysisId}/export?format=csv|json`.

## Stack

- Backend: Python 3.12, FastAPI, Pydantic, SQLAlchemy (async), Alembic, Celery, Redis
- Database: PostgreSQL with PostGIS (16 locally through Compose, 17 on Render)
- Frontend: Angular, TypeScript, Leaflet, ECharts
- Data: Open-Meteo historical weather data, plus a deterministic synthetic layer for
  fine-grained spatial variation. Synthetic values are labelled synthetic in API
  responses, the UI, and reports. They are not measurements.
- Infrastructure: Docker Compose for local development, GitHub Actions for CI,
  Vercel for the frontend deployment, and Render free instances for the portfolio
  backend deployment

## Local setup

Prerequisites: Docker with Compose. For host-side development also Python 3.12
with [uv](https://docs.astral.sh/uv/getting-started/installation/) and the Node
version in `.nvmrc`.

```bash
cp -n .env.example .env
docker compose up -d db redis
docker compose run --rm api alembic upgrade head
docker compose up api worker beat frontend
```

Open the dashboard at `http://localhost:4200`. The API answers at
`http://localhost:8000/healthz` and `http://localhost:8000/readyz`; with the
default `.env`, the browser calls it at `http://localhost:8000/api/v1`, so keep
that port published. `FRONTEND_API_BASE_URL` and `FRONTEND_APP_ENV` are
frontend build-time settings passed through Compose; rebuild the frontend image
after changing them. The
`.env.example` defaults use the Compose service hostnames (`db`, `redis`). Generate a real `JWT_SECRET_KEY` for anything beyond
throwaway local runs; see docs/ENVIRONMENT.md.

To run the backend directly on the host instead, start only the infrastructure with
Compose, change the `db` and `redis` hostnames in `.env` to `localhost`, then:

```bash
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --reload --port 8000
```

## Portfolio deployment

`render.yaml` defines the free Render deployment: one Docker web service and
one Render Postgres database. Render has no free background-worker instance,
and a workspace gets one free Key Value instance, so the portfolio deployment
runs Celery worker, Beat, and an ephemeral Redis inside the web container after
applying Alembic migrations. That keeps the demo free, but it is not a
production topology: the web service spins down when idle, scheduled work only
runs while it is awake, broker/cache state resets on restart, and free Postgres
expires after 30 days. The current free database was created on
2026-12-30, so it expires around 2027-01-29. Continuity options, in order
of preference: export with `pg_dump` and restore into a recreated free
database (free, keeps the demo, loses nothing if done before expiry);
move to another free Postgres provider with PostGIS and update
`DATABASE_URL`; or upgrade to the smallest paid Render Postgres before
expiry. No paid resource is created automatically; the decision is the
owner's before 2027-01-29. Postgres remains the source of truth, and the Beat
sweeper re-enqueues queued analyses after a restart. Split worker and Beat into
paid services with paid database and managed Redis plans before relying on
HeatScope for real users or durable data.

The frontend is deployed separately on Vercel at
https://heatscope-beryl.vercel.app. Its build-time
`FRONTEND_API_BASE_URL` points at https://heatscope-api.onrender.com/api/v1,
and the Render `CORS_ALLOWED_ORIGINS` value includes the exact Vercel origin.
Refresh cookies use `COOKIE_SECURE=true` and `COOKIE_SAMESITE=none` for that
cross-site portfolio deployment. Render tracks the `main` branch.

## Tests and quality gates

```bash
cd backend
uv run pytest tests/unit
docker compose --profile test up -d db-test
uv run pytest tests/integration
uv run ruff check . && uv run ruff format --check .
uv run mypy app tests

cd ../frontend
npm ci
npm run lint && npm run format:check && npm run typecheck
npm test
npm run test:scripts
npm run build
npm run check:api
```

The Playwright core journey runs against the full Compose stack on a weekly
schedule and on manual workflow dispatch, not on every pull request; see
[frontend/README.md](frontend/README.md).

Git hooks (formatting, lint, no-emoji, commit message format). The frontend
hooks call the binaries in `frontend/node_modules`, so run `npm ci` there first:

```bash
cd backend && uv run pre-commit install --install-hooks
uv run pre-commit install --hook-type commit-msg
git config commit.template .gitmessage
```

## Documentation

Engineering standards, architecture, API conventions, and workflow rules live in
[docs/](docs/README.md). Read those before contributing. The agent-facing summary is
[SKILL.md](SKILL.md).

## Licence

No licence has been chosen yet. All rights reserved until one is added.
