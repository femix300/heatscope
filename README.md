# HeatScope

Urban heat intelligence and monitoring platform. A user selects a geographic area,
requests a temperature analysis for a date range, and receives temperature statistics
and a GeoJSON heatmap from an asynchronous processing pipeline. Monitoring rules
evaluate areas on a schedule and raise alerts when thresholds are breached.

Status: in development. The backend foundation is in place: configuration, logging,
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
status polling, and results with a GeoJSON heatmap, charts, statistics, and
provenance. Monitoring lands in a later phase.

## Stack

- Backend: Python 3.12, FastAPI, Pydantic, SQLAlchemy (async), Alembic, Celery, Redis
- Database: PostgreSQL 16 with PostGIS
- Frontend: Angular, TypeScript, Leaflet, ECharts
- Data: Open-Meteo historical weather data, plus a deterministic synthetic layer for
  fine-grained spatial variation. Synthetic values are labelled synthetic in API
  responses, the UI, and reports. They are not measurements.
- Infrastructure: Docker Compose for local development, GitHub Actions for CI,
  Vercel for the frontend preview, and Render free instances for the portfolio
  backend deployment

## Local setup

Prerequisites: Docker with Compose. For host-side development also Python 3.12
with [uv](https://docs.astral.sh/uv/getting-started/installation/) and the Node
version in `.nvmrc`.

```bash
cp .env.example .env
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
expires after 30 days. Postgres remains the source of truth, and the Beat
sweeper re-enqueues queued analyses after a restart. Split worker and Beat into
paid services with paid database and managed Redis plans before relying on
HeatScope for real users or durable data.

The frontend is deployed separately on Vercel. Its build-time
`FRONTEND_API_BASE_URL` must point at the Render API, and the Render
`CORS_ALLOWED_ORIGINS` value must include the exact Vercel origin. Refresh
cookies use `COOKIE_SECURE=true` and `COOKIE_SAMESITE=none` for that cross-site
portfolio deployment.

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

The Playwright core journey runs against the full Compose stack; see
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
