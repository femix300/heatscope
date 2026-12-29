---
name: heatscope-workflow
description: Engineering rules for building HeatScope (FastAPI + Angular urban heat intelligence platform). Read before writing or reviewing any HeatScope code. Adapted from NACOS-OAU backend docs and Peter's ICE/surveytools conventions.
---

# HeatScope Workflow

Full docs live in `docs/`. This file is the enforceable summary. If this file and
`docs/` disagree, fix both in the same PR.

## Stack

FastAPI + Pydantic + SQLAlchemy 2.x + Alembic, PostgreSQL/PostGIS, Celery + Redis,
Angular (standalone, Signals, RxJS, Leaflet, ECharts), Docker Compose, GitHub Actions.
Modular monolith + worker. No microservices, no Kubernetes.

## Non-negotiables

1. mypy strict (backend) and TypeScript strict (frontend) pass. No `Any`/`any` escapes.
2. Pydantic-validate every external input at the boundary. Reject, never silently coerce.
3. `os.environ` only in `backend/app/core/config.py`. Settings fail fast at startup.
4. Structured JSON logging, requestId on every log/response. No `print`, no secrets/PII in logs.
5. One envelope everywhere: `{success, data, meta{requestId, timestamp, pagination?}}`;
   errors `{success: false, error{code, message, details?}, meta}`. Codes come from the
   closed catalogue in `core/errors.py`. Raise typed `AppError`s; central handlers only
   place errors become HTTP.
6. Layering: router -> service -> repository -> DB. Services take repository protocols,
   never FastAPI types or SQLAlchemy sessions. External services behind interfaces in
   `integrations/`.
7. Module grammar per feature: `router.py`, `schemas.py`, `service.py`,
   `repository.py`, `models.py`, `dependencies.py` under
   `backend/app/modules/<feature>/`. Plain layer names because dotted file
   names are not importable in Python.
8. Default-deny auth. Router-level role gates + service-level ownership checks.
   401 vs 403 discipline. Argon2, short-lived JWT in memory, HttpOnly refresh cookie.
9. Async jobs: POST returns 202 + job ID, Postgres owns job status, idempotency keys
   on submission, idempotent retries, no duplicate results/alerts.
10. Synthetic data labelled synthetic everywhere. Every analysis records provenance.
11. Tests ship with behaviour: unit (fake repos) + integration (real PostGIS).
    One Playwright e2e journey. No tests = not ready.
12. Lockfile-pinned deps, frozen CI installs. New dependency needs PR justification.
13. Branches: `<type>/<short-kebab-description>` off main (feature/, fix/, refactor/,
    test/, docs/, chore/, ci/, perf/), one concern, deleted after merge. Conventional
    Commits `type(scope): imperative lowercase summary`. Small PRs with Summary/Test
    plan/Risk, squash merge, CI green before merge. Full rules: `docs/GIT_WORKFLOW.md`.
14. Docs updated in the same PR as code. Docs/code drift is a bug.
15. Code must not look generated. No emojis anywhere in the repo, commits, or PRs.
    Comments are sparse and explain why, never what. Docstrings only where they add
    contract information. No TODO/FIXME, placeholders, stub implementations, mock data
    outside tests, dumping-ground utils files, or abstraction for a single caller.
    Specific domain names, small functions, match surrounding style, plain factual
    docs with no marketing language. Full rules: `docs/CODING_STANDARDS.md`.
16. Never invent library APIs; verify against installed versions or official docs.
    Run tests/lint/typecheck before committing and report what was run.

## Adding a feature (short form)

Model + Alembic migration -> Pydantic contracts (+ error codes) -> repository ->
service -> router (auth gates at router) -> register in composition root -> config/
.env.example/ENVIRONMENT.md if needed -> unit + integration tests -> OpenAPI/docs -> PR.
Full recipe: `docs/ADDING_A_FEATURE.md`.

## Quality gates

Ruff + mypy strict + pytest (unit, integration) + ESLint/Prettier + strict typecheck +
frontend tests/build + gitleaks + Docker build, all in GitHub Actions from commit one.
Pre-commit hooks stay fast (format/lint staged, commit message).

## Do not build (v1)

ML prediction, satellite/street-view segmentation, IoT ingestion, multi-tenant billing,
shared-package monorepo, elaborate RBAC/external IdP, Prometheus metrics (until deployed).
