# Adoption Notes: NACOS + ICE + surveytools -> HeatScope

Sources reviewed 2026-12-24: NACOS-OAU/backend `docs/` (12 files, private repo),
femix300/ICE, and Peter's own commits on omegadigitaltech/surveytools `backend` branch.

## Kept nearly as-is (universal contract discipline)

- One success envelope + one error envelope, stable machine-readable error codes,
  requestId in logs and responses. Chose the NACOS shape
  (`{success, data, meta}`) over ICE's (`{ok, data, requestId}`) because meta carries
  pagination and timestamp cleanly.
- Centralised error handling; typed errors; handlers never hand-build error responses.
- Boundary validation of all inputs (Zod there, Pydantic here).
- Layering with services free of framework/ORM types, repositories owning persistence,
  one-way dependency flow, small public surfaces.
- Config validated at startup, fail fast, `.env.example` in sync, env access confined
  to one module.
- Structured logging with redaction, correlation IDs, `/healthz` vs `/readyz`.
- Versioned API, plural kebab-case resources, correct status codes, capped pagination,
  ISO 8601 UTC, camelCase JSON, UUID public IDs.
- Default-deny auth, router-level gates + service-level ownership, 401/403 discipline,
  CORS allowlist, rate limits stricter on auth.
- Test pyramid: unit with hand-written fakes, integration against real DB, tests
  required with behaviour, deterministic tests.
- Conventional Commits with scopes, short-lived branches, small PRs with
  Summary/Test plan/Risk, squash merge.
- CI gates: lint, typecheck, tests, build, secret scan. Docs in the same PR.
- Feature recipe as definition of done (ADDING_A_FEATURE).
- Module grammar from Peter's surveytools work
  (`<feature>.controller/service/repo/schema/routes/model`), translated to Python
  (`router/schemas/service/repository/models`). This was cleaner in practice than
  both NACOS's mixed layer folders and ICE's layer folders.
- External services behind lib/integration clients (ICE nomba-client, surveytools
  brevo-email) -> `integrations/` interfaces.

## Adapted (stack translation)

- Express middleware/helmet -> FastAPI middleware + security headers + rate limiting.
- Zod -> Pydantic v2. Prisma -> SQLAlchemy 2.x + Alembic. pino -> structured JSON logging.
- Vitest/Supertest -> pytest + httpx, PostGIS integration DB.
- ESLint/Prettier/tsconfig strictness -> Ruff + mypy strict (Python); Angular keeps
  ESLint/Prettier/strict TS almost verbatim.
- Husky/lint-staged/commitlint -> pre-commit framework, kept fast; heavy checks in CI.
- Factory-function DI + composition root -> constructor injection + FastAPI `Depends`,
  `main.py` as composition root.
- Exact pinning -> lockfiles (`uv.lock`, `package-lock.json`) with frozen CI installs,
  rather than pinning every direct dependency by hand.

## Dropped (overkill for a solo portfolio build)

- pnpm/Turborepo monorepo with 8 shared packages + PACKAGE_TEMPLATE. Two folders
  (backend/, frontend/) give the same boundaries without workspace overhead.
- SERVICE_TEMPLATE / multi-service readiness. Add when a second deployable exists;
  the Celery worker shares the backend codebase.
- Auth0 delegation and tenure-based RBAC from NACOS SECURITY.md (design intent there,
  not fully implemented). Simple user/admin roles + ownership checks first.
- Prometheus `/metrics` and scheduled OSV CVE workflow with ignore management.
  Deferred until public deployment; gitleaks + Dependabot meanwhile.
- Mandatory approving review. Solo project: CI + disciplined self-review is the gate.
- The NACOS em-dash ban and its enforcement scripts. Team style quirk, not engineering value.
- Heavy pre-push sweeps. Fast hooks locally, heavy gates in CI.
- Writing all 12 docs before code. We wrote the core set now because Peter asked for
  the system up front; each doc is short and maps to a real rule.

## Gaps in the source projects that HeatScope fixes

- ICE had lint/typecheck/test scripts but **no CI**. HeatScope has GitHub Actions from
  commit one; enforcement by automation, not habit.
- Docs drift: ICE_ENGINEERING.md prescribed `src/modules/` + `src/utils/` that never
  existed; NACOS README lagged the code; NACOS folder prescription diverged from the
  real tree. HeatScope rule: code/docs disagreement is fixed in the same PR, and the
  module grammar we documented is the one Peter already proved in surveytools.
- surveytools: Peter's clean `src/` + `lib/` + `tests/` + `docs/` island sat beside
  legacy clutter and a legacy envelope. HeatScope starts clean with one envelope.
- NACOS SECURITY.md was partly future-tense design. HeatScope security doc only
  promises what v1 actually implements.
