# Розгорнута система

Застосунок YourPathUkma розгорнуто публічно в Microsoft Azure.

| | |
|---|---|
| **Сайт** | https://yourpath.blackbush-960afa87.francecentral.azurecontainerapps.io |
| **Swagger UI (API)** | https://yourpath.blackbush-960afa87.francecentral.azurecontainerapps.io/api-docs |
| **Перевірка стану** | https://yourpath.blackbush-960afa87.francecentral.azurecontainerapps.io/health |

## Як увійти

Вхід лише через Microsoft 365 з корпоративною поштою `@ukma.edu.ua` (вимога FR-012). Пароль застосунок не бачить і не зберігає. Після першого входу застосунок просить вказати курс і спеціальність.

- **Студент:** профіль із лічильниками кредитів, каталог дисциплін із фільтрами, побажання (рівні навантаження, напрями, викладачі), конструктор плану з перевіркою кредитів, збереження чернеток і вибір актуального плану. Для наявності AI, PDF та запуску САЗ у конкретній ревізії див. [докази приймання](../validation/release-acceptance.md).
- **Адміністратор:** користувачі, модерація змін каталогу, запуск і журнал синхронізації, напрями, журнал аудиту. Роль `admin` отримують пошти зі змінної `ADMIN_EMAILS` при першому вході.

## Де і як працює

```
Браузер ──HTTPS──▶ Azure Container Apps (yourpath) ──▶ Azure Database for PostgreSQL
                      один Docker-образ zarraban/yourpath         (база yourpath, PostgreSQL 16)
                      ├─ /            фронтенд (React)
                      └─ /api/v1/...  API (FastAPI)
```

- **Застосунок:** Azure Container Apps, регіон France Central, одна репліка (0,5 vCPU, 1 ГіБ). Фронтенд і API працюють в одному контейнері на одному адресі, тому refresh-cookie (`SameSite=strict`, `Secure`) працює без CORS.
- **Образ:** [`zarraban/yourpath`](https://hub.docker.com/r/zarraban/yourpath) на Docker Hub (публічний, без секретів).
- **База даних:** Azure Database for PostgreSQL (Flexible Server, Burstable). Міграції Alembic застосовуються при старті.
- **Секрети** (`JWT_SECRET`, рядок підключення до бази, секрет застосунку Microsoft Entra) зберігаються як secrets Container Apps, а не в образі чи репозиторії.
- **Вхід:** застосунок зареєстровано в Microsoft Entra, адреса `…/auth/callback` додана до дозволених redirect URI.
- Підписка Azure for Students: регіони обмежені політикою (Norway East, France Central, Austria East, Sweden Central, Switzerland North).

## Обмеження та активні прапорці

- **Активні прапорці в Azure:** `APP_ENV=production`, `SEED_DEMO_DATA=1`, `SAZ_AUTORUN=1`, `SAZ_REMOTE_LOGIN=1`, `AI_ENABLED=1`, `AI_AUTORUN=1`, `EMBEDDINGS_ENABLED=1` (`LLM_MODEL=gemini-3.5-flash-lite`, `EMBEDDING_MODEL=gemini-embedding-001`). Сертифікатні програми (`CERTIFICATE_PROGRAMS`) вимкнено за замовчуванням. Повний довідник змінних: [`.env.example`](../../.env.example).
- **Оновлення каталогу САЗ.** У розгорнутому контейнері увімкнено серверний парсинг і віддалений вхід до САЗ (`SAZ_AUTORUN=1`, `SAZ_REMOTE_LOGIN=1`, зашифровані сесії через `SAZ_SESSION_KEY`), а також доступний ручний імпорт JSON у «Синхронізація». Опублікований каталог змінюється після схвалення пропозицій у «Модерації». Кроки описано в [README](../../README.md#оновлення-каталогу-саз).
- Одна репліка: міграції виконуються при старті, а фонові задачі живуть у процесі застосунку.
- **Каталог демонстраційний.** У розгорнутій базі 4 демо-дисципліни («Функціональне програмування», «Основи кібербезпеки», «Управління цифровим продуктом», «Алгоритми та структури даних») і 3 напрями (Data Science, Cybersecurity, Software Engineering), щоб студент міг користуватися каталогом і конструктором плану. Застосунок сіє демо-дані лише в порожню базу, а тут уже є реальні користувачі, тому каталог додано вручну зсередини контейнера (`az containerapp exec`). Демо-користувачі й демо-плани не створювались. Повний каталог САЗ з'являється лише після запуску парсера й схвалення змін у черзі модерації (парсер працює локально, див. [README](../../README.md)).

## Як перевірити

```bash
curl https://yourpath.blackbush-960afa87.francecentral.azurecontainerapps.io/health
# {"status":"ok","version":"1.0.0","message":"All systems operational"}
```

Далі відкрийте сайт і увійдіть поштою `@ukma.edu.ua`.

---
**Нотатка щодо використання ШІ:** сторінку створено за допомогою Claude (Claude Code) за станом реального розгортання (ресурси Azure, змінні середовища, журнали контейнера). Перевірка: `GET /health` = 200, головна сторінка й Swagger відкриваються, вхід через Microsoft підтверджено вручну. Розділ про демонстраційний каталог оновлено за допомогою Claude (Claude Code) після додавання демо-даних; перевірка: `GET /api/v1/disciplines` розгорнутого API повертає 4 дисципліни.

**Використання ШІ.** Codex описав імпорт каталогу САЗ в Azure. Перевірка: тести API та адмінського екрана з вимкненим серверним обходом.

## Використання ШІ

Codex уточнив опис розгорнутої версії для #300. Перевірка — звірка з матрицею приймання.

**Використання ШІ (оновлення прапорців).** Antigravity (Gemini 4 Hydrogen) актуалізував прапорці Azure-розгортання за виводом `az containerapp show -n yourpath -g yourpath-rg` і додав посилання на `.env.example`.
