#!/usr/bin/env bash
# Використання ШІ: Codex виніс підготовку тестової БД із workflow. Перевірка: bash -n.
set -euo pipefail

POSTGRES_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(24))')"
echo "::add-mask::$POSTGRES_PASSWORD"
export POSTGRES_PASSWORD
container="nfr-postgres-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
docker run --detach --name "$container" --publish 127.0.0.1::5432 \
  --env POSTGRES_PASSWORD --env POSTGRES_DB=yourpath_test postgres:16
endpoint="$(docker port "$container" 5432/tcp)"
for attempt in {1..30}; do
  if docker exec "$container" pg_isready -h 127.0.0.1 -U postgres -d yourpath_test; then
    echo "TEST_DATABASE_URL=postgresql://postgres:$POSTGRES_PASSWORD@$endpoint/yourpath_test" >> "$GITHUB_ENV"
    exit 0
  fi
  sleep 1
done
exit 1
