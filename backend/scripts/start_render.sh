#!/usr/bin/env bash

# Free Render portfolio topology: API, worker, Beat, and ephemeral Redis share
# one web container. Postgres remains the source of truth across restarts.
redis-server \
  --bind 127.0.0.1 \
  --protected-mode yes \
  --port 6379 \
  --save '' \
  --appendonly no \
  --dir /tmp \
  --maxmemory 64mb \
  --maxmemory-policy noeviction &
redis_pid=$!

for attempt in $(seq 1 30); do
  if redis-cli ping >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
redis-cli ping >/dev/null || exit 1

alembic upgrade head || exit $?

celery -A app.workers.celery_app:celery_app worker --beat \
  --loglevel=info --concurrency=1 &
worker_pid=$!

uvicorn app.main:create_app --factory --host 0.0.0.0 \
  --port "${PORT:-8000}" &
api_pid=$!

trap 'kill "$redis_pid" "$worker_pid" "$api_pid"' TERM INT
wait -n "$redis_pid" "$worker_pid" "$api_pid"
status=$?
kill "$redis_pid" "$worker_pid" "$api_pid" 2>/dev/null || true
exit "$status"
