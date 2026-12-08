# Data Model

Діаграма (ER, PlantUML): [`uml/data-model.plantuml`](uml/data-model.plantuml) · зображення: [`uml/svg/data-model.svg`](uml/svg/data-model.svg)

Фізична реалізація (SQLAlchemy, Alembic): моделі в [`src/db/models`](../../src/db/models), міграції в [`migrations`](../../migrations). Відхилення від цієї моделі описано в docstring [`src/db/enums.py`](../../src/db/enums.py) та в `docs/api/contract.md`.

![Data model](uml/svg/data-model.svg)

Джерела: `Project-Description.md` (ключові функції), `requirements.md` (глосарій, FR-001…FR-013, PERF/REL/SEC/USE), `traceability-matrix.md` (компоненти), `component-diagram.plantuml`, `deployment.puml` (усі дані, включно з файлами документів, зберігаються в одній БД PostgreSQL), `sequence-generate-plan.puml` (потік AI-генерації). Сутності `AuditLog` і `AIGenerationRequest` додано за результатами [`threat-model.md`](threat-model.md).

## Нотація

| Позначка | Значення |
|---|---|
| `<<PK>>` | Первинний ключ. `<<PK, FK>>` на кількох полях означає складений ключ зв'язкової таблиці |
| `<<FK>>` / `<<unique>>` | Зовнішній ключ / унікальне поле (природний ключ) |
| `<<PII>>` (рожевий) | Сутність містить персональні дані |
| `{PII}` | Поле з персональними даними |
| `{sensitive}` | Чутливе поле, що не є PII напряму, але визначає права доступу або є репутаційно чутливим |
| `<<security>>` (синій) | Сутність, додана для виконання SEC-001 / REL-001 і контрзаходів з `threat-model.md` |
| `*` | Обов'язкове поле (NOT NULL) |

## 1. Ключові функції → сутності

Модель покриває всі 7 ключових функцій з `Project-Description.md`.

| # | Функція | Сутності | Вимоги |
|---|---|---|---|
| 1 | Особистий кабінет: лічильники кредитів, історія планів, «Оновити» з САЗ | `User`, `StudentProfile` (`credits_used_*`, `saz_synced_at`), `IndividualPlan` (`status`, `origin = saz_sync`) | FR-004, FR-012, SEC-001 |
| 2 | Конструктор плану: дисципліни по триместрах, рівні навантаження, конфлікти з нормативними | `PlanPreferences`, `TrimesterLoad`, `PreferenceDirection`, `IndividualPlan`, `PlanItem`, `DeaneryPlanDocument`, `NormativeCourseEntry` | FR-001, FR-003, FR-004, FR-007 |
| 3 | AI-генерація плану з 2–3 альтернативами та поясненнями (`sequence-generate-plan.puml`) | `PlanPreferences` (вхід), `InstructorPreference` (фільтр каталогу до LLM), `Course` (затверджений каталог), `AIGenerationRequest` (спроби ≤ 3), `IndividualPlan` (зберігається як `draft`), `PlanItem.ai_explanation`, `PlanAlternative` | FR-005, FR-006, FR-009, FR-010, PERF-001, REL-001 |
| 4 | Каталог дисциплін із фільтрацією | `Course`, `Instructor`, `CourseInstructor`, `Direction`, `CourseDirection` | FR-005, FR-007, FR-013, PERF-002 |
| 5 | Сертифікатні програми: case-insensitive звірка з каталогом | `CertificateProgram`, `CertificateProgramCourse` (`raw_title` → `course_id`), `Course.title_normalized`, `PlanPreferences.certificate_program_id` | Опис проєкту, п. 5 |
| 6 | Контроль кредитного нормативу: 240 / 25 / 54, 57–60 на рік | `StudentProfile.credits_used_*` (похідні), `PlanItem.category`, `Course.credits`, `Course.kind`, `IndividualPlan.total_credits` | FR-002, FR-003, FR-010 |
| 7 | Адміністрування парсингу САЗ і черга модерації | `SyncJob`, `ModerationItem`, `User.role`, `AuditLog` | FR-008, FR-011, PERF-002 |

## 2. Сутності та їхня ідентичність

Усі сурогатні ключі — `bigint` (Long), генеруються БД (`GENERATED ALWAYS AS IDENTITY`); зовнішні ключі теж `bigint`. Такі id послідовні, тому їх легко перебрати: захист від доступу до чужих записів забезпечує лише перевірка власника на сервері (R3 у threat model), а не «непередбачуваність» id.

| Сутність | Первинний ключ | Унікальні поля (`<<unique>>`) | Призначення | Дані |
|---|---|---|---|---|
| `User` | `id` | `ms_oid`, `email` | Обліковий запис (студент або адмін) після Microsoft SSO. `ms_oid` зберігає унікальний ідентифікатор користувача від Microsoft SSO. Спочатку вхід було реалізовано через Google, тому поле мало назву `google_sub`; його перейменовано на `ms_oid` міграцією `0004_microsoft_auth` | **PII** |
| `StudentProfile` | `user_id` (PK = FK, 1:1 з `User`) | — | Курс, спеціальність, лічильники кредитів | **PII** |
| `PlanPreferences` | `id` | — | Побажання студента на навчальний рік | **PII** |
| `PreferenceDirection` | (`preferences_id`, `direction_id`) | — | 1–3 обрані напрямки (FR-007) | — |
| `TrimesterLoad` | (`preferences_id`, `trimester`) | — | Рівень навантаження на триместр (FR-001, FR-003) | — |
| `InstructorPreference` | (`preferences_id`, `instructor_id`) | — | Бажані / небажані викладачі (FR-005) | **PII, sensitive** |
| `DeaneryPlanDocument` | `id` | — | Завантажений документ деканату: файл (`content`, у PostgreSQL) і метадані | **PII** |
| `NormativeCourseEntry` | `id` | — | Нормативна дисципліна, розпізнана з документа | — |
| `IndividualPlan` | `id` | — | План студента на рік (draft / submitted / awaiting_deanery / approved) | **PII** (через `student_id`) |
| `PlanItem` | `id` | — | Дисципліна плану в триместрі | — |
| `PlanAlternative` | `id` | — | Альтернатива 1..3 для слота (FR-009) | — |
| `AIGenerationRequest` | `id` | — | Запит генерації: статус, спроби, токени, хеш prompt | Службові (`student_id`) |
| `Course` | `id` | `saz_code` | Дисципліна з каталогу САЗ | Публічні, висока цілісність |
| `Instructor` | `id` | — | Викладач | **PII** (ПІБ) |
| `CourseInstructor` | (`course_id`, `instructor_id`) | — | Хто викладає дисципліну | — |
| `Direction` | `id` | `name` | Напрямок розвитку | Публічні |
| `CourseDirection` | (`course_id`, `direction_id`) | — | Прив'язка дисципліни до напрямку | — |
| `CertificateProgram` | `id` | — | Сертифікатна програма з сайту факультету | Публічні |
| `CertificateProgramCourse` | `id` | — | Дисципліна програми; `course_id` — результат звірки | Публічні |
| `SyncJob` | `id` | — | Запуск парсингу (FR-008, FR-011) | Службові (`initiated_by`) |
| `ModerationItem` | `id` | — | Зміна каталогу, що чекає схвалення адміна | Службові (`reviewed_by`) |
| `AuditLog` | `id` | — | Журнал доступу та змін, append-only (SEC-001) | **PII** (`ip`, `old_value`/`new_value`) |

## 3. Персональні та чутливі дані

| Поле | Категорія | Чому чутливе | Як захищене (див. `threat-model.md`) |
|---|---|---|---|
| `User.email`, `User.full_name`, `User.ms_oid` | PII, пряма ідентифікація | Ідентифікують студента | Доступ лише власнику (R3); не передаються в LLM (R1) |
| `User.role` | sensitive (права) | Визначає доступ до адмін-модулів | Змінюється лише іншим адміном, не з тіла запиту (R2) |
| `StudentProfile.specialty`, `course_year` | PII; `course_year` ще й визначає права (FR-001, FR-003) | Освітні дані студента | `course_year` змінює лише синхронізація з САЗ або адмін (`course_year_source`, R15) |
| `StudentProfile.credits_used_*` | PII (академічний прогрес) | Освітні дані | Похідні, обчислюються сервером (R15) |
| `PlanPreferences`, `TrimesterLoad`, `PreferenceDirection` | PII (через `student_id`) | Особисті вподобання | Доступ лише власнику (R3) |
| `InstructorPreference.kind = unwanted` | PII + sensitive (репутаційне) | Витік списку «небажаних викладачів» шкодить і студенту, і викладачу | Лише id викладача в prompt; доступ лише власнику (R1, R3) |
| `DeaneryPlanDocument.content` (файл), `original_filename` | PII | Файл містить ПІБ і спеціальність; назва файлу часто містить прізвище | Файл зберігається в PostgreSQL (TZ-3, окремого файлового сховища в `deployment.puml` немає); шифрування бекапів БД; доступ лише власнику (R3, R12) |
| `IndividualPlan`, `PlanItem`, `PlanAlternative` | PII (через `student_id`) | Академічний план студента | SEC-001: доступ лише власнику, кожна спроба в `AuditLog` (R3) |
| `Instructor.full_name` | PII (публічна службова інформація) | Персональні дані викладача | Відображається лише як частина каталогу |
| `AuditLog.ip`, `old_value`, `new_value` | PII | IP-адреса; копії змінених записів | Лише INSERT для застосунку, доступ лише адміну, зберігання ≥ 1 рік (R9) |
| `AIGenerationRequest.prompt_sha256` | службові | Текст prompt не зберігається навмисно | R1 |
| Облікові дані САЗ студента | **критичні, навмисно відсутні в моделі** | Дали б доступ до всього профілю студента в САЗ | R14: не зберігати |
| JWT / refresh-токени | критичні (у моделі не зберігаються) | Дають доступ до сесії | Cookie `HttpOnly` (R7) |

Публічні дані з високою вимогою до **цілісності** (від них залежить валідація 240 / 25 / 57–60): `Course`, `Direction`, `CertificateProgram*`, `ModerationItem`.

## 4. Бізнес-правила, закладені в модель

- `PreferenceDirection`: від 1 до 3 записів на `PlanPreferences` (FR-007), перевірка на сервері.
- `TrimesterLoad.is_auto = true` і заборона ручної зміни для `course_year = 4` (FR-003).
- `PlanAlternative.rank` ∈ 1..3 (FR-009). Заміна (`is_selected`) перевіряє ліміт 25 кредитів вільного вибору (FR-010).
- `Course.kind = normative` не може бути в `PlanItem`: нормативні дисципліни надходять лише з `NormativeCourseEntry`.
- `IndividualPlan.status` за замовчуванням `draft` (FR-004). `total_credits` і `credits_used_*` обчислюються сервером.
- Нові та змінені дисципліни потрапляють у `Course` лише через `ModerationItem.status = approved` (FR-008).
- `SyncJob` фіксує дату, ініціатора, статус, лічильники і помилку (FR-011).
- `AuditLog` — append-only: без UPDATE і DELETE (SEC-001).
- AI-генерація (`sequence-generate-plan.puml`): дисципліни небажаних викладачів (`InstructorPreference.kind = unwanted`) відфільтровуються Catalog Service **до** виклику LLM; у prompt не потрапляють id і email студента (ADR-003); `AIGenerationRequest.attempts` ≤ 3; результат зберігається як `IndividualPlan.status = draft` після повторної перевірки лімітів.

## 5. Відкриті питання

- **«Оновити» з САЗ (R14).** Як отримати затверджений план студента, не зберігаючи його облікові дані САЗ. Модель поки передбачає лише `IndividualPlan.origin = saz_sync` і `StudentProfile.saz_synced_at`.

## Використання ШІ

- **Що створено/змінено:** модель даних (`uml/data-model.plantuml`) і цей документ складено за допомогою Claude (Claude Code) на основі `Project-Description.md`, `requirements.md`, `AGENTS.md`, `traceability-matrix.md`, `component-diagram.plantuml`, `uml/deployment.puml`, `sequence-generate-plan.puml`. Сутності `AuditLog`, `AIGenerationRequest` і поля `course_year_source`, `sha256`, `raw_snapshot*` додано за результатами STRIDE-аналізу (`threat-model.md`). Тип ключів змінено з `UUID` на `bigint` на прохання команди.
- **Як перевірено:** діаграму відрендерено PlantUML без помилок; вручну звірено, що кожна з 7 ключових функцій має сутності, кожна сутність має PK, а позначки `{PII}` відповідають таблиці розділу 3; посилання на FR / NFR / Test звірено з `requirements.md` і `rtm.md`.
- **Редагування (виправлення документації):** за допомогою Claude (Claude Code) замінено неіснуюче посилання `database.md` на посилання до коду (`src/db`, `migrations`), оновлено діапазон FR-001…FR-013, прибрано неіснуючу вимогу «НФВ-1» (замість неї FR-013 і PERF-002 для каталогу), статуси плану узгоджено з `src/db/enums.py`, додано примітку про історичну назву поля `google_sub`, виправлено заголовок цього розділу. Перевірено звіркою з `requirements.md`, `traceability-matrix.md`, `src/db/models/users.py` і `src/db/enums.py`; PlantUML-діаграму не змінювано і не перерендерювано.
- **Виправлення після проміжного оцінювання (01.11.2026, Claude):** у таблиці сутностей (розділ 2) і в таблиці PII (розділ 3) поле `User.google_sub` замінено на `ms_oid` з поясненням про перейменування. **Як перевірено:** назву поля й унікальність зіставлено з `src/db/models/users.py:24` (`ms_oid`, `unique=True`), `src/api/auth_service.py` і міграцією `migrations/versions/0004_microsoft_auth.py` (перейменування `google_sub` → `ms_oid`, констрейнт `uq_users_ms_oid`) за виводом `grep`. PlantUML-діаграму `uml/data-model.plantuml` і `uml/svg/data-model.svg` цим комітом не змінено, у них ще може бути `google_sub`; тести не запускались.
- **Уточнення статусів плану (Claude Code):** застосунок виставляє лише `draft` і `submitted`; `awaiting_deanery` і `approved` зарезервовані для майбутньої синхронізації зі САЗ (див. `docs/api/contract.md`, «План на майбутнє»). Перевірка: grep по `src/` підтвердив, що інших переходів немає.
