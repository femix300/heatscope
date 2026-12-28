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
heatmap. Monitoring lands in a later phase. The Angular frontend arrives in
Phase 5.

## Stack

- Backend: Python 3.12, FastAPI, Pydantic, SQLAlchemy (async), Alembic, Celery, Redis
- Database: PostgreSQL 16 with PostGIS
- Frontend (Phase 5): Angular, TypeScript, Leaflet
- Data: Open-Meteo historical weather data, plus a deterministic synthetic layer for
  fine-grained spatial variation. Synthetic values are labelled synthetic in API
  responses, the UI, and reports. They are not measurements.
- Infrastructure: Docker Compose for local development, GitHub Actions for CI

## Local setup

Prerequisites: Docker with Compose, Python 3.12, and
[uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
cp .env.example .env
docker compose up -d db redis
docker compose run --rm api alembic upgrade head
docker compose up api worker beat
```

The API then answers at `http://localhost:8000/healthz` and
`http://localhost:8000/readyz`. The `.env.example` defaults use the Compose service
hostnames (`db`, `redis`). Generate a real `JWT_SECRET_KEY` for anything beyond
throwaway local runs; see docs/ENVIRONMENT.md.

To run the backend directly on the host instead, start only the infrastructure with
Compose, change the `db` and `redis` hostnames in `.env` to `localhost`, then:

```bash
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --reload --port 8000
```

## Tests and quality gates

```bash
cd backend
uv run pytest tests/unit
docker compose --profile test up -d db-test
uv run pytest tests/integration
uv run ruff check . && uv run ruff format --check .
uv run mypy app tests
```

Git hooks (formatting, lint, no-emoji, commit message format):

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
