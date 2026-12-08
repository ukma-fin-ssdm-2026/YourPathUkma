# Розгортання на Microsoft Azure (один Docker-контейнер)

Застосунок збирається в **один образ**: зібраний фронтенд (React) і API (FastAPI) працюють в одному процесі й на одному адресі. Образ збирає CI (GitHub Container Registry, тег за SHA коміту) або ви вручну (Docker Hub), а Azure Container Apps його запускає. Окремий nginx не потрібен.

Навіщо один контейнер: refresh-cookie видається з `SameSite=strict`, `Secure` і шляхом `/api/v1/auth`, а фронтенд ходить на відносний `/api/v1`. На одному origin це працює без CORS.

```
Браузер ──HTTPS──▶ Azure Container Apps (ingress) ──▶ контейнер yourpath :3000
                                                        ├─ /            фронтенд (frontend/dist)
                                                        └─ /api/v1/...  API (FastAPI)
                                                              │
                                                              ▼
                                            Azure Database for PostgreSQL
```

## Що потрібно мати

- обліковий запис Azure з підпискою (підійде Azure for Students) і [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli);
- обліковий запис Docker Hub;
- доступ до app registration у Microsoft Entra (tenant НаУКМА): потрібні `MS_TENANT_ID`, `MS_CLIENT_ID` і серверний `MS_CLIENT_SECRET`.

## 1. Збірка й публікація образу

**Автоматично (CI).** Після зеленого CI на `main` воркфлоу [`publish-container.yml`](../../.github/workflows/publish-container.yml) збирає образ, запускає його (smoke-тест: `/openapi.json` і головна сторінка з фронтендом) і публікує як `ghcr.io/<власник>/yourpath:<SHA коміту>`. Щоб у збірку потрапили ідентифікатори Microsoft, додайте в налаштуваннях репозиторію (Settings → Secrets and variables → Actions → **Variables**) змінні `VITE_MS_CLIENT_ID` і `VITE_MS_TENANT`. Це публічні значення, не секрети. Без них фронтенд збереться без входу через Microsoft.

> Пакет у GHCR за замовчуванням приватний: Azure потрібні облікові дані для його завантаження (`--registry-server ghcr.io --registry-username ... --registry-password <PAT з read:packages>`) або зробіть пакет публічним.

**Вручну (наприклад, Docker Hub):**

```bash
docker build -t <user>/yourpath:1 \
  --build-arg VITE_MS_CLIENT_ID=<Application (client) ID> \
  --build-arg VITE_MS_TENANT=<Directory (tenant) ID> .
docker login
docker push <user>/yourpath:1
```

На Mac з процесором Apple додайте `--platform linux/amd64`: lock-файл залежностей зафіксовано для Linux/amd64.

`VITE_MS_CLIENT_ID` і `VITE_MS_TENANT` це публічні ідентифікатори, вони вшиваються у збірку фронтенду. Секрети в образ не потрапляють (`.dockerignore` пропускає лише код, міграції, фронтенд і специфікацію API).

> Публічний репозиторій на Docker Hub бачать усі. Якщо образ має бути закритим, зробіть репозиторій private і передайте облікові дані в Azure (`--registry-username/--registry-password`).

## 2. Ресурси в Azure

```bash
az login
az extension add --name containerapp --upgrade
az provider register --namespace Microsoft.App
az provider register --namespace Microsoft.OperationalInsights

az group create --name yourpath-rg --location westeurope
```

**База даних (PostgreSQL).** SQLite всередині контейнера не підходить: дані зникнуть при перезапуску.

```bash
az postgres flexible-server create \
  --resource-group yourpath-rg --name yourpath-db-<унікальне-ім'я> --location westeurope \
  --admin-user yourpath --admin-password '<надійний-пароль>' \
  --sku-name Standard_B1ms --tier Burstable --storage-size 32 --version 16 \
  --public-access 0.0.0.0          # дозволяє доступ службам Azure
az postgres flexible-server db create \
  --resource-group yourpath-rg --server-name yourpath-db-<унікальне-ім'я> --database-name yourpath
```

Рядок підключення: `postgresql://yourpath:<пароль>@yourpath-db-<ім'я>.postgres.database.azure.com:5432/yourpath?sslmode=require` (спецсимволи пароля треба закодувати для URL).

**Середовище й застосунок.**

```bash
az containerapp env create --name yourpath-env --resource-group yourpath-rg --location westeurope

az containerapp create --name yourpath --resource-group yourpath-rg --environment yourpath-env \
  --image <реєстр>/<образ>:<тег> \
  --target-port 3000 --ingress external \
  --min-replicas 1 --max-replicas 1 --cpu 0.5 --memory 1.0Gi \
  --secrets jwt-secret='<випадковий-рядок-від-48-символів>' db-url='<рядок-підключення>' ms-client-secret='<секрет-Entra>' \
  --env-vars APP_ENV=production COOKIE_SECURE=1 SEED_DEMO_DATA=0 \
             JWT_SECRET=secretref:jwt-secret DATABASE_URL=secretref:db-url MS_CLIENT_SECRET=secretref:ms-client-secret \
             MS_TENANT_ID=<tenant-id> MS_CLIENT_ID=<client-id> ADMIN_EMAILS=<ваша-пошта>@ukma.edu.ua
```

Секрет для `JWT_SECRET`: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

> Тримайте **одну репліку** (`--min-replicas 1 --max-replicas 1`): міграції Alembic виконуються при старті, а фонові задачі синхронізації живуть у процесі застосунку.

Адреса застосунку (HTTPS видається автоматично):

```bash
az containerapp show --name yourpath --resource-group yourpath-rg \
  --query properties.configuration.ingress.fqdn --output tsv
```

Після цього додайте адресу в налаштування (вона відома лише тепер):

```bash
az containerapp update --name yourpath --resource-group yourpath-rg \
  --set-env-vars ALLOWED_REDIRECT_URIS=https://<fqdn>/auth/callback CORS_ORIGINS=https://<fqdn>
```

## 3. Microsoft Entra

У Microsoft Entra виберіть **Authentication → Add a platform → Web** і додайте
redirect URI `https://<fqdn>/auth/callback`. Фронтенд передає код і PKCE verifier
до `POST /api/v1/auth/microsoft`. Обмін коду на токени виконує FastAPI.
Передайте секрет реєстрації через `MS_CLIENT_SECRET` як секрет Container Apps.
[Потік авторизації Microsoft](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow#redirect-uris-for-single-page-apps-spas).

## 4. Змінні середовища

| Змінна | Значення в production |
|---|---|
| `APP_ENV` | `production` (вимагає `MS_TENANT_ID`, `MS_CLIENT_ID` і `COOKIE_SECURE=1`) |
| `JWT_SECRET` | секрет, мінімум 32 символи (Azure secret) |
| `DATABASE_URL` | PostgreSQL з `?sslmode=require` (Azure secret) |
| `MS_TENANT_ID`, `MS_CLIENT_ID` | з app registration типу Web |
| `MS_CLIENT_SECRET` | секрет реєстрації Web, передається через Azure secret |
| `AI_ENABLED`, `AI_AUTORUN` | `1` для AI-генерації з налаштованим провайдером. `LLM_API_KEY` передається через Azure secret |
| `CERTIFICATE_PROGRAMS` | `1` для показу сертифікатних програм |
| `SAZ_AUTORUN`, `SAZ_REMOTE_LOGIN` | `1` для віддаленого входу та серверного обходу. `SAZ_SESSION_KEY` передається через Azure secret |
| `REVIEWS_URL` | HTTPS-адреса сервісу відгуків, якщо доступна |
| `COOKIE_SECURE` | `1` (за замовчуванням) |
| `ALLOWED_REDIRECT_URIS` | `https://<fqdn>/auth/callback` |
| `CORS_ORIGINS` | `https://<fqdn>` |
| `ADMIN_EMAILS` | пошти, які при першому вході отримують роль адміністратора |
| `SEED_DEMO_DATA` | `0` (або `1` для демо-каталогу при порожній БД) |
| `FRONTEND_DIST`, `PORT` | задано в образі (`/app/frontend/dist`, `3000`). Якщо ingress уже налаштовано на інший порт (раніше образ слухав `8000`), змініть `--target-port` або задайте `PORT=8000` |
| `AI_ENABLED`, `AI_AUTORUN` | `1`, `1` — увімкнення AI-планувальника |
| `LLM_API_KEY`, `LLM_MODEL` | секрет Azure (`gemini-api-key`) та назва моделі (наприклад, `gemini-3.5-flash-lite`) |
| `EMBEDDINGS_ENABLED`, `EMBEDDING_API_KEY`, `EMBEDDING_MODEL` | `1`, секрет Azure (`gemini-api-key`), `gemini-embedding-001` |
| `SAZ_AUTORUN`, `SAZ_REMOTE_LOGIN`, `SAZ_SESSION_KEY` | `1`, `1`, секрет Fernet (`saz-session-key`) для серверного обходу й віддаленого входу до САЗ |
| `CERTIFICATE_PROGRAMS` | `0` (вимкнено за замовчуванням) або `1` для ввімкнення сертифікатних програм у UI |

Повний перелік усіх змінних середовища та прапорців (у тому числі rate limiter та параметри парсера) наведено у [`.env.example`](../../.env.example).

## 5. Перевірка

```bash
az containerapp revision list --name yourpath --resource-group yourpath-rg \
  --query "[?properties.active].{revision:name,image:properties.template.containers[0].image}" --output table
YOURPATH_FQDN=$(az containerapp show --name yourpath --resource-group yourpath-rg \
  --query properties.configuration.ingress.fqdn --output tsv)
curl -fsS "https://$YOURPATH_FQDN/health"
curl -fsS "https://$YOURPATH_FQDN/api/v1/config"
```

Відкрийте `https://<fqdn>/`, увійдіть через Microsoft. Swagger UI: `https://<fqdn>/api-docs`. Журнал контейнера: `az containerapp logs show --name yourpath --resource-group yourpath-rg --follow`.

Перевірити образ локально до деплою: `JWT_SECRET=<32+ символів> POSTGRES_PASSWORD=<пароль> docker compose --profile app up --build`, далі `http://localhost:3000`.

## 6. Оновлення версії

Дочекайтеся нового образу (CI публікує його після кожного злиття в `main`) або опублікуйте тег вручну та виконайте:

```bash
az containerapp update --name yourpath --resource-group yourpath-rg --image <реєстр>/<образ>:<новий-тег>
```

## 7. Перевірка резервного відновлення й відкату

1. Для знімка приймання зафіксуйте дату, SHA образу та активну ревізію через команду в розділі 5.
2. Виберіть доступний момент відновлення в Azure Database for PostgreSQL Flexible Server. Відновіть БД на окремий сервер за [інструкцією Microsoft](https://learn.microsoft.com/en-us/azure/postgresql/backup-restore/how-to-restore-latest-restore-point). Для приймального прогону використовуйте тестові дані.
3. Підключіть відновлену БД до тестового застосунку через окремий секрет. Перевірте міграції на старті, доступність плану й документа після перезапуску та правильність кредитного підсумку. Додайте до [#299](../validation/release-acceptance.md) час відновлення, версію схеми та результат сценарію.
4. Відкат образу перевірте в тестовому застосунку з попереднім тегом SHA. Спершу звірте сумісність попереднього образу із відновленою схемою. Міграції при старті застосовуються вперед, тому повернення образу саме по собі не відновить попередній стан БД.

Доказ виконання відновлення та відкату на цільовій ревізії додається до матриці приймання.

## Оновлення залежностей Python в образі

Образ ставить Python-залежності з `requirements-ci.lock` (усі версії зафіксовано з хешами, `pip install --require-hashes --only-binary :all:`). Файл генерований, руками його не редагуйте. Після зміни `requirements.txt` або `requirements-dev.txt` перегенеруйте його й закомітьте в тому ж PR:

```bash
pip install uv
uv pip compile requirements.txt requirements-dev.txt --python-version 3.12 --python-platform linux \
  --generate-hashes --no-build --no-header -o requirements-ci.lock
```

## Обмеження й безпека

- **Парсер САЗ.** Образ містить Playwright і Chromium. Для серверного входу перевірте запуск Chromium з активною пісочницею, задайте `SAZ_AUTORUN=1`, `SAZ_REMOTE_LOGIN=1` і `SAZ_SESSION_KEY` через секрет Azure. PostgreSQL зберігає зашифровані сесії окремо для кожного адміністратора. [Підключення САЗ](../../README.md#серверний-вхід-до-саз)
- Не кладіть секрети в образ чи змінні збірки: `JWT_SECRET`, пароль бази й `MS_CLIENT_SECRET` передаються тільки як secrets Container Apps.
- Образ запускається від непривілейованого користувача `app` (uid 10001) і має `HEALTHCHECK` на `/health`. Один образ і одна репліка достатні для навчального проєкту; горизонтальне масштабування потребує винесення міграцій і фонових задач.

## Орієнтовна вартість

PostgreSQL Burstable B1ms ≈ 12–15 USD на місяць, Container Apps при невеликому навантаженні кілька USD, Docker Hub безкоштовно (один приватний репозиторій). Точні ціни: [Azure Pricing Calculator](https://azure.microsoft.com/pricing/calculator/). Зупинка БД й застосунку, коли вони не потрібні, економить кошти.

---
**Нотатка щодо використання ШІ:** документ створено за допомогою Claude (Claude Code) за кодом проєкту (`Dockerfile`, `src/api/frontend_site.py`, `src/api/tokens.py`, `docker-compose.yml`, `.github/workflows/publish-container.yml`). Команди `az` і параметри Azure не запускались у реальній підписці: їх треба перевірити під час першого розгортання за актуальною документацією Azure.

**Використання ШІ.** Codex описав запуск ізольованого браузера і персональні сесії. Перевірка — тести сесій та збірка контейнера.

**Оновлення для PR перенесення на актуальний `main` (Claude Code):** порт за замовчуванням змінено на 3000 (як в образі API на `main`), публікація йде через `publish-container.yml` (GHCR, тег за SHA), залежності з `requirements-ci.lock`. Перевірка: збірка образу `--platform linux/amd64`, запуск контейнера й запити `/health`, `/`, `/path/create`, невідомий `/api/...` (JSON 404), `/assets/...` (404), `/openapi.json`; контейнер `healthy`, у файловій системі образу немає `.env*`, `*.sqlite`, `saz_raw`, тестів. Команди `az` не запускались.

## Використання ШІ — узгодження #300

Codex уточнив серверний вхід Microsoft, перевірку ревізії та процедуру резервного відновлення. Перевірка — звірка з кодом і Microsoft Learn. Команди Azure та відновлення під час цієї зміни не запускалися.
