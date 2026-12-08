# syntax=docker/dockerfile:1
#
# Один контейнер: зібраний фронтенд + API (FastAPI роздає frontend/dist, див. src/api/frontend_site.py).
# Збірка: docker build -t yourpath --build-arg VITE_MS_CLIENT_ID=<id> --build-arg VITE_MS_TENANT=<tenant> .
# Запуск: див. docs/deployment/azure.md (змінні середовища, PostgreSQL, Microsoft Entra).
#
# Використання ШІ: Codex підготував образ API (Linux/amd64 build, міграції й HTTP 200 від API).
# Codex додав ізольований Chromium для персональних сесій САЗ. Перевірка: запуск браузера і тест парсера.
# Claude Code додав етап збірки фронтенду, роздачу dist і PORT. Перевірка: збірка образу й запуск контейнера.

# ---------- Етап 1: збірка фронтенду ----------
FROM node:22-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS frontend
WORKDIR /build

COPY frontend/package.json frontend/package-lock.json frontend/
# --ignore-scripts: скрипти встановлення пакетів не виконуються (бінарні залежності Vite йдуть як optionalDependencies)
RUN cd frontend && npm ci --ignore-scripts

COPY frontend frontend
# Типи API генеруються зі специфікації, яка лежить у репозиторії
COPY docs/api/openapi-generated.json docs/api/openapi-generated.json

# Публічні ідентифікатори Entra вшиваються у збірку; секрети сюди НЕ передаються
ARG VITE_MS_CLIENT_ID=""
ARG VITE_MS_TENANT="organizations"
ENV VITE_USE_MOCKS=false \
    VITE_API_BASE=/api/v1 \
    VITE_MS_CLIENT_ID=${VITE_MS_CLIENT_ID} \
    VITE_MS_TENANT=${VITE_MS_TENANT}
RUN cd frontend && npm run gen:api && npm run build

# ---------- Етап 2: API + збірка фронтенду ----------
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
WORKDIR /app
# Спільний перевірений Linux/Python 3.12 lock включає також інструменти CI.
COPY requirements-ci.lock requirements-saz.lock ./
RUN pip install --no-cache-dir --require-hashes --only-binary :all: -r requirements-ci.lock -r requirements-saz.lock
RUN apt-get update \
    && apt-get install --yes --no-install-recommends libatomic1 \
    && python -m playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
COPY --chown=app:app src ./src
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app alembic.ini ./
COPY --from=frontend --chown=app:app /build/frontend/dist ./frontend/dist
RUN chown app:app /app
USER app
ENV PORT=3000 FRONTEND_DIST=/app/frontend/dist
EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import os,sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','3000'), timeout=3).status == 200 else 1)"

# --proxy-headers: за ingress Azure TLS завершується до контейнера, а справжній IP клієнта приходить у X-Forwarded-For
CMD ["sh", "-c", "exec uvicorn src.api.main:app --host 0.0.0.0 --port ${PORT:-3000} --proxy-headers --forwarded-allow-ips='*'"]
