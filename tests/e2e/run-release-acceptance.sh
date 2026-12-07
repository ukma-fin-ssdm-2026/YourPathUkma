#!/usr/bin/env bash
# Використання ШІ: Codex виніс запуск E2E з YAML. Перевірка: bash -n і звірка з попереднім кроком CI.
set -e

export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export NODE_PATH="$RUNNER_TEMP/browser-e2e/node_modules"
postgres_password="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
echo "::add-mask::$postgres_password"
postgres_container=""
backend_pid=""
frontend_pid=""

cleanup() {
  if [[ -n "$backend_pid" ]]; then kill "$backend_pid" 2>/dev/null || true; fi
  if [[ -n "$frontend_pid" ]]; then kill "$frontend_pid" 2>/dev/null || true; fi
  if [[ -n "$postgres_container" ]]; then
    docker logs "$postgres_container" > "$RUNNER_TEMP/e2e-postgres.log" 2>&1 || true
    docker rm -f -v "$postgres_container" >/dev/null || true
  fi
}
trap cleanup EXIT

postgres_container=$(POSTGRES_PASSWORD="$postgres_password" docker run --detach \
  --env POSTGRES_PASSWORD --env POSTGRES_DB=yourpath_e2e \
  --publish 127.0.0.1::5432 postgres:16)
postgres_address=$(docker port "$postgres_container" 5432/tcp)
export DATABASE_URL="postgresql://postgres:$postgres_password@$postgres_address/yourpath_e2e"
for attempt in {1..30}; do
  if docker exec "$postgres_container" pg_isready -h 127.0.0.1 -U postgres -d yourpath_e2e; then
    break
  fi
  if [[ "$attempt" == 30 ]]; then
    echo "PostgreSQL did not become ready in 30 attempts." >&2
    exit 1
  fi
  sleep 1
done

# Full-page navigations in the browser scenario share one rate-limit bucket.
RATE_LIMIT_GLOBAL_MAX=500 python -m uvicorn src.api.main:app --host 127.0.0.1 --port 3000 > "$RUNNER_TEMP/e2e-backend.log" 2>&1 &
backend_pid=$!
npm run dev --prefix frontend -- --host 127.0.0.1 --strictPort > "$RUNNER_TEMP/e2e-frontend.log" 2>&1 &
frontend_pid=$!

wait_for_http() {
  if ! curl --fail --silent --retry 30 --retry-all-errors --retry-delay 1 --max-time 3 "$1" --output /dev/null; then
    echo "$2 did not become ready at $1." >&2
    return 1
  fi
}
wait_for_http http://127.0.0.1:3000/openapi.json FastAPI
wait_for_http http://127.0.0.1:5173/ Vite
node --test tests/e2e/release-acceptance.cjs
