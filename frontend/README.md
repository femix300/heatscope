# HeatScope frontend

Angular dashboard for HeatScope: authentication, study areas drawn on a
Leaflet map, analysis submission and history, and results with a GeoJSON
heatmap, ECharts summaries, statistics, and provenance. Synthetic and hybrid
values are labelled wherever they appear.

## Run with the full stack

From the repository root:

```bash
cp .env.example .env
docker compose up -d db redis
docker compose run --rm api alembic upgrade head
docker compose up api worker beat frontend
```

Open http://localhost:4200. With the default `.env`, the browser calls the API
at http://localhost:8000/api/v1, so the API port must stay published on the host.
`FRONTEND_API_BASE_URL` and `FRONTEND_APP_ENV` are passed to the frontend image
as build arguments. Changing them requires rebuilding the frontend image; the
generated nginx CSP `connect-src` follows the API origin automatically.
Critical CSS inlining is disabled in the production build because Angular's
generated inline script would be blocked by the CSP `script-src 'self'`,
leaving the global stylesheet on print media and the form controls unstyled.

## Vercel deployment

The live frontend is at https://heatscope-beryl.vercel.app. `vercel.json`
prepares this directory as the Vercel project root: frozen npm install,
production Angular build, `dist/frontend/browser` output, SPA rewrites, and
the same security headers as the nginx image. This deploys the frontend only.
The API base URL is build-time configuration through
`FRONTEND_API_BASE_URL`; the portfolio deployment sets it to
`https://heatscope-api.onrender.com/api/v1`, and `vercel.json` allows that API
origin in the CSP `connect-src`. The Render backend CORS origins and secure
cross-site refresh-cookie settings must match the deployed Vercel domains.

## Run the frontend on the host

Use the Node version in the repository `.nvmrc` and the npm version in
`packageManager`:

```bash
npm ci
npm start
```

The API, worker, database, and Redis still need to run, for example through
Compose as above without the `frontend` service.

## Generated API types

`src/app/api/openapi.json` is the committed backend OpenAPI snapshot and
`src/app/api/generated/` is generated from it with `@hey-api/openapi-ts`.
Do not edit generated files by hand.

```bash
npm run generate:api
npm run check:api
```

`generate:api` exports a fresh snapshot from the backend (it uses
`backend/.venv` when present, otherwise `uv`) and regenerates the types.
`check:api` regenerates into a temporary directory and fails when the
committed types differ. CI also checks the snapshot against the backend.

## Quality gates

```bash
npm run lint
npm run format:check
npm run typecheck
npm test
npm run test:scripts
npm run build
npm run check:api
```

## End-to-end journey

With the full Compose stack running:

```bash
npx playwright install chromium
npm run e2e
```

The journey registers, logs in, draws an area, submits a clearly labelled
synthetic analysis, waits for it to succeed, and checks the heatmap,
statistics, and provenance. CI runs it on a weekly schedule and on manual
workflow dispatch, not on every pull request.

## Dependency overrides

`package.json` overrides `cross-spawn`, `js-yaml`, and `semver` to patched
versions because the OpenAPI generator dependency tree otherwise resolved
versions with high or critical audit findings. Remove an override only when
`npm audit --audit-level=high` stays clean without it.
