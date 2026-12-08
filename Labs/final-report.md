# Фінальний звіт проєкту YourPathUkma

**Команда:** SOLIDni · **Факультет інформатики НаУКМА** · **Версія:** [`0.22.0`](../CHANGELOG.md#0220---2026-12-08) · **Репозиторій:** [ukma-fin-ssdm-2026/YourPathUkma](https://github.com/ukma-fin-ssdm-2026/YourPathUkma)

**YourPathUkma** — вебплатформа (модульний моноліт на FastAPI + React/TypeScript SPA + PostgreSQL 16) для побудови індивідуального навчального плану студента НаУКМА: вибір вибіркових дисциплін по триместрах, контроль кредитного навантаження (240 кредитів / 4 роки, до 25 кредитів вільного вибору, 57–60 кредитів на рік), AI-рекомендації та модерація каталогу САЗ. Детальний опис архітектури й структури див. у [README.md](../README.md) та [Project-Description.md](../Project-Description.md).

---

## 1. Що зроблено

Реалізацію прив’язано до [користувацьких історій](../docs/requirements/user-stories.md), [системних вимог](../docs/requirements/requirements.md) та [матриці простежуваності (RTM)](../docs/requirements/rtm.md); актуальний стан приймання зафіксовано в [release-acceptance.md](../docs/validation/release-acceptance.md).

- **Автентифікація та профіль (`US-008`, `FR-012`, `SEC-001`):** вхід через Microsoft 365 SSO (Authorization Code + PKCE + `nonce`, перевірка `id_token` за JWKS), обмеження корпоративним доменом `@ukma.edu.ua`, ротація refresh-токенів із захистом від повторного використання, онбординг курсу та вибір спеціальності з каталогу САЗ, журнал аудиту (включно з відхиленими спробами доступу до чужих планів).
- **Навантаження та конструктор плану (`US-001`, `US-002`, `US-009`, `FR-001`–`FR-004`):** вибір рівня навантаження по триместрах (2–3 курс) із попередженням про майбутні роки, авторозрахунок залишку для 4 курсу, завантаження та фонова обробка документів деканату, drag-and-drop конструктор і ручний підбір курсів із серверною валідацією лімітів (240 / 25 / 57–60), збереження чернеток, подання актуального плану та експорт PDF.
- **Каталог, напрями та сертифікати (`US-004`, `US-010`):** фільтрація каталогу вибіркових дисциплін, вибір до 3 напрямків розвитку, небажані/бажані викладачі, модулі сертифікатних програм із case-insensitive звіркою назв із САЗ.
- **AI-планувальник (`US-003`, `US-006`, `ADR-003`):** генерація плану через Gemini з поясненнями та 2–3 альтернативами, попередній відбір до 120 дисциплін ([ai-course-selection.md](../docs/ai-course-selection.md)) без доступу до даних інших студентів та опціональне семантичне ранжування ([ai-semantic-selection.md](../docs/ai-semantic-selection.md)).
- **Адміністрування та САЗ (`US-005`, `US-007`, `ADR-002`):** парсер САЗ на Playwright (локальний експорт і віддалений серверний вхід з окремою сесією на адміністратора), імпорт JSON, черга модерації змін, журнал `SyncJob`, керування користувачами й напрямами.
- **Наскрізне приймання:** автоматизований браузерний прогін на Chromium + FastAPI + PostgreSQL працює в CI ([`release-acceptance-e2e.yml`](../.github/workflows/release-acceptance-e2e.yml)), а повний сценарій у розгорнутому середовищі Azure пройдено командою.

### Що не встигли або залишили за межами релізу

- **Персональна синхронізація індивідуального плану студента із САЗ (`R14`):** відкладено до узгодження офіційного джерела даних та правил доступу до персонального кабінету САЗ.
- **Сертифікатні програми в production:** модуль парсингу та case-insensitive звірки з САЗ реалізовано й перевірено тестами, проте прапорець `CERTIFICATE_PROGRAMS` на розгорнутому інстансі залишено вимкненим (`0`).

---

## 2. Як запустити і перевірити

### Розгорнута система (Microsoft Azure)

- **Сайт:** [yourpath.blackbush-960afa87.francecentral.azurecontainerapps.io](https://yourpath.blackbush-960afa87.francecentral.azurecontainerapps.io) (Container App `yourpath`, `yourpath-rg`, France Central, образ `ghcr.io/ukma-fin-ssdm-2026/yourpathukma:35bbc5f…` / `0.21.0`, увімкнено `AI_ENABLED=1`, `AI_AUTORUN=1`, `EMBEDDINGS_ENABLED=1`, `SAZ_AUTORUN=1`, `SAZ_REMOTE_LOGIN=1`).
- **Swagger UI:** […/api-docs](https://yourpath.blackbush-960afa87.francecentral.azurecontainerapps.io/api-docs) · **Health:** […/health](https://yourpath.blackbush-960afa87.francecentral.azurecontainerapps.io/health) · **Деталі розгортання:** [deployed-system.md](../docs/deployment/deployed-system.md), [azure.md](../docs/deployment/azure.md).

### Локальний запуск (детально — у [README.md](../README.md))

```bash
# 1. Один контейнер (фронтенд + API + PostgreSQL)
cp .env.example .env
JWT_SECRET=<мінімум 32 символи> docker compose --profile app up --build   # http://localhost:3000

# 2. Або окремо API (Python 3.12) і frontend (Node.js 22)
uvicorn src.api.main:app --reload --port 3000
cd frontend && npm ci && npm run gen:api && cp .env.example .env.local && npm run dev
```

### Тестові облікові записи та вхід для демо

- **Azure:** вхід через Microsoft 365 з поштою `@ukma.edu.ua`. Початкове демонаповнення складалося з чотирьох дисциплін і трьох напрямів, окремі демо-користувачі в Azure БД не створювались. Під час авторизованої перевірки 08.12.2026 лічильник каталогу вибіркових показав 795 позицій. Повноту імпорту із САЗ ще потрібно перевірити. [Доказ A5](../docs/validation/release-acceptance.md#категорії-дисциплін-після-модерації-289).
- **Локальний API / Swagger:** при першому старті створюються демо-користувачі; отримати JWT-токен можна командами `python -m scripts.issue_token admin@ukma.edu.ua` або `python -m scripts.issue_token student@ukma.edu.ua`.
- **Локальний frontend без Entra ID:** у `frontend/.env.local` задати `VITE_USE_MOCKS=true` (або `full` без бекенду) та опціонально `VITE_MOCK_ROLE=admin`.

---

## 3. Докази якості

| Напрямок | Підтвердження та ключові показники | Посилання |
|---|---|---|
| **CI/CD** | Workflow `CI` (`build`: ruff, bandit, OpenAPI diff, pytest з `--cov-fail-under=80`; `frontend`: audit, lint, typecheck, Vitest, build). За вибіркою DORA (90 запусків на `main`): **97,78%** зелених, частота **29,33/тиждень**, медіана виконання **2,68 хв** | [ci.yaml](../.github/workflows/ci.yaml) · [Усі зелені запуски `main`](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/actions/workflows/ci.yaml?query=branch%3Amain+is%3Asuccess) · [Зафіксований прогін `44419656294`](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/actions/runs/44419656294) · [dora-summary.md](../docs/ci-cd/dora-summary.md) |
| **Покриття тестами** | **86%** рядків і гілок у зафіксованому HTML-звіті (216 тестів на дату зняття; поточний поріг CI — **≥ 80%**, швидкий і повільний `-m slow` набори на PostgreSQL 16) | [docs/testing/coverage/README.md](../docs/testing/coverage/README.md) · [testing-strategy.md](../docs/testing/testing-strategy.md) · [test-plan.md](../docs/validation/test-plan.md) |
| **SonarQube Cloud (до → після рефакторингу / поточний стан)** | **Security:** `E` (16) → `C` (1 відкритий false-positive `POSTGRES_PASSWORD` у CI) · **Reliability:** `C` (28) → `A` (0 bugs) · **Technical Debt:** `2h 24min` → `0 min` після рефакторингу (`10 min` / 2 Code Smells на поточному `main`) · **Duplications:** `5,5%` → `0,0%` · **Quality Gate:** `Passed` (обов’язкова перевірка `SonarCloud Code Analysis` на `main`) | [sonarcloud-report.md](../docs/refactoring/sonarcloud-report.md) |
| **Реліз за SemVer** | Поточна версія **`0.22.0`** (тег `v0.22.0`), автоматичне керування через `python-semantic-release` за Conventional Commits | [pyproject.toml](../pyproject.toml) · [CHANGELOG.md](../CHANGELOG.md) · [release.yml](../.github/workflows/release.yml) · [pr-title.yml](../.github/workflows/pr-title.yml) |
| **Надійність** | Знайдено **19** проблем (22 рядки класифікації), виправлено **7** (у т.ч. 5 із 6 критичності «Висока»); **41** тест надійності в `tests/reliability/` з обов’язковим job `reliability-tests` у CI | [reliability-report.md](../docs/reliability/reliability-report.md) · [scavenger-hunt.md](../docs/reliability/scavenger-hunt.md) |

---

## 4. Відомі обмеження та наступні кроки

- **Відкриті знахідки надійності:** у [reliability-report.md](../docs/reliability/reliability-report.md) зафіксовано 12 відкритих знахідок (зокрема синхронний `httpx.post` у шляху входу, відсутність TTL/очищення застарілих `RefreshToken`, не захищені `OSError` при записі файлу сесії та відсутність ліміту часу для фонової обробки документа; водночас виклик `check_annual_minimum` уже інтегровано в `src/services/plan_workload.py`).
- **Архітектурні обмеження поточного розгортання:** одна репліка контейнера (`minReplicas=1, maxReplicas=1`), залежність від зовнішньої структури САЗ та університетського Microsoft Entra (доступи й MFA), а також вимкнений у проді прапорець `CERTIFICATE_PROGRAMS` (усі інші модулі — AI-генерація, embeddings, серверний парсинг і віддалений вхід до САЗ — увімкнено).
- **Залишкові зауваження CI/SonarCloud:** у поточному аналізі SonarCloud відкрито лише **3** зауваження (усі `S8544` щодо `pip install -r` уже закрито переведенням workflow на `requirements-ci.lock` з хешами): 1 `MAJOR` (`yaml:S2068` — тестовий `POSTGRES_PASSWORD` у `.github/workflows/ci.yaml:38`) та 2 `CRITICAL` Code Smells (`python:S8396` — явне значення за замовчуванням для опціонального поля в `src/api/routes/system.py:83` і `src/parser/bundle.py:46`, техборг 10 хв).
- **Що команда зробила б далі:** інтегрувати платформу із сайтом відгуків **RateUKMA** (актуальні посилання на відгуки по кожній дисципліні), збирати фідбек і фіксити баги від реальних користувачів після запуску серед студентів, закрити решту відкритих знахідок надійності (зокрема №16, №17), увімкнути `CERTIFICATE_PROGRAMS=1` після фінальної звірки програм із САЗ, а також реалізувати персональну синхронізацію планів із САЗ (`R14`) та масштабування на інші факультети НаУКМА.

---

## 5. Хто що зробив

> *Розділ підготовлено як місце для заповнення учасниками команди (склад із [TeamCharter.md](../TeamCharter.md)).*

| Учасник | Ключові PR та короткий опис внеску |
|---|---|
| Оксана ([@Sanna001](https://github.com/Sanna001)) | • **Архітектура та документація:** AGENTS.md і опис проєкту ([#8](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/8), [#14](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/14)), ADR, UML-діаграми розгортання та генерації плану, виправлення HLD і моделі загроз ([#47](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/47), [#49](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/49), [#52](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/52), [#67](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/67))<br>• **API та бізнес-правила:** перша версія REST API та OpenAPI-специфікації ([#68](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/68)), серверна валідація бізнес-правил плану та скидання identity в PostgreSQL ([#90](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/90)), рівні навантаження за TDD та налагодження межі medium/high ([#120](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/120), [#122](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/122)), PDF-експорт для актуальних планів ([#366](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/366))<br>• **Сертифікати та безпека:** UI сертифікатних програм для студентів і звірка з САЗ для адміністратора, пункт навігації ([#329](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/329), [#330](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/330)), аудит відхилених спроб доступу до чужих планів (SEC-001) ([#328](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/328))<br>• **Тестування, CI/CD і розгортання:** розділення швидкого й повільного наборів тестів у CI ([#279](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/279), [#280](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/280)), звіт про надійність і результати регресійного тестування ([#252](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/252), [#203](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/203)), єдиний образ із фронтендом і API та розгортання в Azure ([#368](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/368)) |
| Данило ([@nemaproblem478](https://github.com/nemaproblem478)) | **Вимоги й дані:** користувацькі історії та критерії приймання ([#29](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/29)), шар SQLAlchemy, моделі БД і міграції ([#82](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/82)).<br>**Кредити та життєвий цикл плану:** узгодження підсумків конструктора з серверним обліком, перевірка кредитних лімітів і прогнозу ([#350](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/350), [#355](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/355)), вибір єдиного актуального плану й явне збереження AI-пропозиції ([#358](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/358), [#360](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/360)), серверне визначення категорії вибіркових дисциплін за освітньою програмою ([#361](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/361)).<br>**Тестування й CI/CD:** тест-план ([#163](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/163)), браузерний сценарій збереження чернеток і перевірки прогнозу на PostgreSQL у CI ([#364](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/364)), публікація образів із тегом SHA в GHCR і порівняння DORA-метрик ([#272](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/272), [#275](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/275)).<br>**Відкриті PR:** повернення актуального плану в чернетку ([#375](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/375)) та узгодження вимог, API-контракту й матриці приймання з реалізацією ([#376](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/376)). |
| Дар'я ([@dchorna](https://github.com/dchorna)) | • AI-модуль та сертифікати: AI-планувальник на Google Gemini API з анонімізованими промптами,фоновим воркером, генерацією альтернатив і серверною пост-валідацією (#231), веб-парсер і рушій звірки сертифікатних програм із каталогом САЗ (#30) • Бізнес-логіка API та плани: MVP-ендпоінти, адмін-маршрути, сертифікати й початковий контур AI-генерації (#81, #87, #134), валідація правил планів, сертифікатів і полів деканату (#170, #237), авторозрахунок навантаження 4-го курсу (#303), єдиний облік кредитів із блокуванням конкурентних змін (#304) та PDF-експорт індивідуального плану (#302) Безпека, БД та надійність: серверний rate limiting, захист X-Forwarded-For і обробка Retry-After на бекенді й фронтенді (#307), зміцнення міграцій БД, індексів і токенів (#301), readiness-проба /health/ready з fault-injection тестами (#243), класифікація відмов і оцінка критичності (#238), план покращення Stage 3 (#276)• Тестування та якість коду: налаштування статичного аналізу (black, flake8, pre-commit) (#88), TDD-валідація домену й property-based тести на hypothesis (#125, #127), рефакторинг тестів у AAA, тести авторизації, бізнес-правил та NFR SEC-001 (#106, #124, #143, #144, #161)|
| Владислав ([@zarraban](https://github.com/zarraban)) | • **UI та інтеграція:** повний інтерфейс, інтеграція з API, пошук у каталозі й UX-поліш ([#91](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/91), [#101](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/101), [#349](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/349))<br>• **AI-пошук і підбір:** відбір кандидатів, семантичний пошук через embeddings і приймання AI-планувальника ([#332](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/332), [#333](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/333), [#337](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/337))<br>• **Бекенд і САЗ:** парсер САЗ, модерація, віддалений вхід і документи деканату ([#174](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/174), [#239](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/239), [#348](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/348))<br>• **Якість і CI/CD:** тестування й поріг покриття ≥80%, рефакторинг SonarCloud та автоматичний SemVer-реліз ([#119](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/119), [#197](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/197), [#198](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/pull/198)) |

---

## Використання ШІ

Звіт `Labs/final-report.md` сформовано за допомогою AI-асистента Antigravity (модель Gemini 4 Hydrogen) на основі актуальної гілки `main` (реліз `0.22.0`). Усі факти, метрики, посилання на файли в `docs/` і команди запуску звірено з першоджерелами репозиторію (`README.md`, `CHANGELOG.md`, `pyproject.toml`, `TeamCharter.md`, `.github/workflows/`, `docs/requirements/`, `docs/refactoring/sonarcloud-report.md`, `docs/reliability/reliability-report.md`, `docs/ci-cd/dora-summary.md`, `docs/testing/coverage/README.md`, `docs/deployment/deployed-system.md`), стан розгортання в Azure перевірено через `az containerapp show -n yourpath -g yourpath-rg`, актуальні метрики й відкриті проблеми SonarCloud — через SonarCloud API (`ukma-fin-ssdm-2026_YourPathUkma`), а перелік PR Владислава — через `gh pr list --author zarraban --state all`.

Codex допоміг підготувати рядок про внесок Данила. Номери й зміст PR звірено з історією Git та переліком PR автора, стан відкритих PR — із GitHub.

Codex уточнив опис каталогу Azure. Початкове демонаповнення звірено з описом розгортання, кількість видимих позицій — зі спостереженням у Safari від 08.12.2026 і доказом A5.
