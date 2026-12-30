FROM node:24.22.1-bookworm-slim AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY angular.json eslint.config.js openapi-ts.config.mjs tsconfig.json tsconfig.app.json tsconfig.spec.json tsconfig.e2e.json nginx.conf.template ./
COPY public ./public
COPY scripts ./scripts
COPY src ./src

ARG FRONTEND_API_BASE_URL=http://localhost:8000/api/v1
ARG FRONTEND_APP_ENV=development
ENV FRONTEND_API_BASE_URL=$FRONTEND_API_BASE_URL
ENV FRONTEND_APP_ENV=$FRONTEND_APP_ENV
RUN node scripts/write-environment.mjs && npm run build

FROM nginxinc/nginx-unprivileged:1.29-alpine

COPY --from=build /app/nginx.generated.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist/frontend/browser /usr/share/nginx/html

USER nginx
EXPOSE 4200

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget --quiet --tries=1 --spider http://127.0.0.1:4200/ || exit 1
