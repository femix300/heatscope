# HeatScope

Urban heat intelligence and monitoring platform. A user selects a geographic area,
requests a temperature analysis for a date range, and receives temperature statistics
and a GeoJSON heatmap from an asynchronous processing pipeline. Monitoring rules
evaluate areas on a schedule and raise alerts when thresholds are breached.

Status: in development. This repository currently contains the engineering docs and
project standards. Application code is being built in phases, starting with the
backend foundation.

## Planned stack

- Backend: Python, FastAPI, Pydantic, SQLAlchemy, Alembic, Celery, Redis
- Database: PostgreSQL with PostGIS
- Frontend: Angular, TypeScript, Leaflet
- Data: Open-Meteo historical weather data, plus a deterministic synthetic layer for
  fine-grained spatial variation. Synthetic values are labelled synthetic in API
  responses, the UI, and reports. They are not measurements.
- Infrastructure: Docker Compose for local development, GitHub Actions for CI

## Documentation

Engineering standards, architecture, API conventions, and workflow rules live in
[docs/](docs/README.md). Read those before contributing. The agent-facing summary is
[SKILL.md](SKILL.md).

## Licence

No licence has been chosen yet. All rights reserved until one is added.
