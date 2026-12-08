# Тест-план — YourPathUkma

- Стан на 2026-10-29 (оновлено після взаємного огляду команди Rehab)
- Автор: команда SOLIDni
- Пов'язані документи: [стратегія тестування](../testing/testing-strategy.md), [RTM](../requirements/rtm.md), [вимоги](../requirements/requirements.md), [модель загроз](../architecture/threat-model.md), [журнал оглядів](review-log.md)

**Обсяг.** Тестуємо реалізований код бекенду: правила плану (`src/services/plan_rules.py`), CRUD і валідацію планів (`src/api/routes/plans.py`), каталог дисциплін (`src/api/routes/disciplines.py`). Свідомо НЕ тестуємо: генерацію плану мовною моделлю (FR-009, PERF-001, REL-001), парсер САЗ і SyncJob (FR-008, FR-011, PERF-002) — ці частини ще реалізовані як заглушки; автентифікацію (Microsoft 365 SSO, FR-012) — у коді лише заглушка, що приймає будь-який токен; USE-001 (потрібні реальні користувачі).

**Критерії виходу.** Усі тести плану зелені в CI (завдання `build` і `frontend`); покриття `src/` не нижче 80 % (`--cov-fail-under=80`, мета зі [стратегії](../testing/testing-strategy.md), поточне значення 85 %); mutation score `plan_rules.py` не нижче 60 % (поточне 63 %); немає відкритих критичних дефектів і знахідок рівня High (bandit, `npm audit`).

**Ризики.** З них починається таблиця (за [моделлю загроз](../architecture/threat-model.md)):
- обхід лімітів кредитів 25 / 240 через API (R15) — найдорожча помилка для студента;
- доступ до чужого плану за ID (R3, SEC-001);
- студент 4 курсу обходить заборону ручного навантаження (FR-003, R15);
- редагування або видалення плану не в статусі `draft`.

## Тест-кейси

Один рядок — один тест-кейс. Таблицю згруповано за модулями; для кожного з трьох модулів є кейси двох рівнів (модульний та інтеграційний).

| № | Компонент/функція | Рівень тесту | Тип | Очікуваний результат / критерій прийняття | Власник | Вимога |
|---|---|---|---|---|---|---|
| TP-01 | `plan_rules.check_free_elective_total` | модульний | позитивний | Рівно 25.0 кр. вільного вибору за 4 роки → помилок немає | Владислав | FR-010 |
| TP-02 | `plan_rules.check_free_elective_total` | модульний | негативний | Понад 25 кр. → `FREE_ELECTIVE_TOTAL_EXCEEDED`; межові значення 24 / 25 / 26 | Владислав | FR-010 |
| TP-03 | `plan_rules.check_load_levels` | модульний | позитивний | 2 і 3 курс з рівнями навантаження → помилок немає | Владислав | FR-001 |
| TP-04 | `plan_rules.check_load_levels` | модульний | негативний | 4 курс з надісланими рівнями → `LOAD_LEVELS_NOT_ALLOWED` | Владислав | FR-003 |
| TP-05 | `POST /api/v1/plans`: правило `check_load_levels` через API | інтеграційний | негативний | 4 курс з `load_levels` → 422, у `details` є `LOAD_LEVELS_NOT_ALLOWED` | Владислав | FR-003 |
| TP-06 | `POST /api/v1/plans` (`create_plan`) | інтеграційний | позитивний | Валідний план → 201, статус `draft`, план у `GET /api/v1/plans` | Дар'я | FR-004 |
| TP-07 | `POST /api/v1/plans` (`create_plan`) | інтеграційний | негативний | Вільні вибіркові понад ліміт → 422 `FREE_ELECTIVE_LIMIT_EXCEEDED`, план не збережено | Дар'я | FR-010 |
| TP-08 | `plans.collect_rule_errors` | модульний | негативний | Без HTTP і БД: дублікат → `DUPLICATE_COURSE`; лише вільні → `ONLY_FREE_ELECTIVES`; вільні понад 25 → `FREE_ELECTIVE_LIMIT_EXCEEDED`; валідний набір → порожній список | Дар'я | FR-010 |
| TP-09 | `PUT /api/v1/plans/{id}` (`update_plan`) | інтеграційний | негативний | План не в статусі `draft` → 409 `PLAN_NOT_EDITABLE` | Дар'я | FR-004 |
| TP-10 | `DELETE /api/v1/plans/{id}` (`delete_plan`) | інтеграційний | негативний | План не в статусі `draft` → 409 `PLAN_NOT_DELETABLE` | Данило | FR-004 |
| TP-11 | `GET /api/v1/plans/{id}` (`get_plan`, `_find_plan`), запит від іншого студента | інтеграційний | негативний | NFR: чужий план → 403 `PLAN_FORBIDDEN` у 100 % спроб | Данило | SEC-001 |
| TP-12 | `POST /api/v1/plans/validate` (`validate_plan`) | інтеграційний | негативний | Порушення правила → 200, `valid: false`, список помилок | Оксана | FR-010 |
| TP-13 | `POST /api/v1/plans/validate` (`validate_plan`) | інтеграційний | негативний | Без токена → 401 | Оксана | FR-010 |
| TP-14 | `POST /api/v1/plans/validate` (`validate_plan`) | інтеграційний | негативний | Невалідна схема (триместр 5) → 422 | Оксана | FR-010 |
| TP-15 | `GET /api/v1/disciplines` (`list_disciplines`) | інтеграційний | позитивний | З токеном → 200 з `disciplines` і `pagination` (limit, offset, total, has_more) | Оксана | FR-013 |
| TP-16 | `GET /api/v1/disciplines` (`list_disciplines`) | інтеграційний | негативний | Без токена → 401 | Оксана | FR-013 |
| TP-17 | `GET /api/v1/disciplines/{id}` (`get_discipline`) | інтеграційний | негативний | Неіснуючий ID → 404 `DISCIPLINE_NOT_FOUND` у форматі `ErrorResponse` | Дар'я | FR-013 |
| TP-18 | `disciplines.to_discipline` | модульний | позитивний | Без HTTP і БД: поля курсу відображаються на модель API; кілька викладачів об'єднуються через кому; вільний вибір має порожні `directions` | Данило | FR-013 |

Нефункціональна вимога SEC-001 покрита рядком TP-11 з вимірюваним порогом: 100 % спроб доступу до чужого плану завершуються кодом 403. Поріг перевіряє виконуваний тест `tests/test_nfr_sec001.py` (див. розділ «Виконуваний нефункціональний тест»). Другу частину вимоги («кожна спроба журналюється») для доступу до планів ще не реалізовано: журнал аудиту поки охоплює лише `/admin/*`, тому в плані її немає.

## Поточний стан кейсів

Автоматизовано 18 із 18 кейсів. Тести TP-08 і TP-17 дописала Дар'я після взаємного огляду, модульний тест TP-18 — Данило. Прогін 2026-10-29 на гілці після злиття `main`: `pytest --cov=src --cov-branch` → усі тести пройшли, покриття `src/` 85 % (цей прогін був до додавання TP-08 і TP-17).

| Кейс | Тест |
|---|---|
| TP-01, TP-02 | `tests/test_plan_rules.py::test_check_free_elective_total_with_previous_years` |
| TP-03, TP-04 | `tests/test_plan_rules.py::test_load_levels_allowed_otherwise`, `test_load_levels_forbidden_on_fourth_course` |
| TP-05 | `tests/test_plan_validation.py::test_create_plan_fourth_course_with_load_levels_is_rejected` |
| TP-06 | `tests/test_db_plans.py::test_create_plan_is_persisted` |
| TP-07 | `tests/test_plan_validation.py::test_create_plan_still_rejects_business_rule_violation` |
| TP-08 | `tests/test_plan_validation.py::test_collect_rule_errors` (параметризований: valid, duplicate, only_free_electives, free_limit_exceeded, free_limit_boundary) |
| TP-09, TP-10 | `tests/test_db_plans.py::test_submitted_plan_is_read_only` |
| TP-11 | `tests/test_db_plans.py::test_foreign_plan_is_forbidden` |
| TP-12 | `tests/test_plan_validation.py::test_validate_returns_200_with_errors_for_business_rule_violation` |
| TP-13 | `tests/test_plan_validation.py::test_validate_requires_token` |
| TP-14 | `tests/test_plan_validation.py::test_validate_schema_violation_is_422` |
| TP-15 | `tests/test_db_plans.py::test_disciplines_pagination`, `tests/test_api_smoke.py::test_disciplines_list_ok` |
| TP-16 | `tests/test_api_smoke.py::test_disciplines_requires_auth` |
| TP-17 | `tests/test_db_plans.py::test_unknown_discipline_returns_404` (статус 404, `code == "DISCIPLINE_NOT_FOUND"`, формат `ErrorResponse`) |
| TP-18 | `tests/test_disciplines_unit.py`: `test_to_discipline_maps_course_fields`, `test_to_discipline_joins_instructors_with_comma` (параметризований: two, three, none), `test_to_discipline_free_choice_has_empty_directions`, `test_to_discipline_keeps_all_directions_in_order` |

Зелений прогін у GitHub Actions для змін після огляду додамо після мерджу.

## Зміни після взаємного огляду

Команда Rehab залишила два зауваження з міткою Blocking; повний відгук і таблиця змін — у [журналі оглядів](review-log.md).

- **Структура кейсів і рівні тестування — враховано.** Для кожного з трьох модулів є кейси двох рівнів (`plan_rules`: TP-01…TP-04 і TP-05; плани: TP-06, TP-07, TP-09…TP-14 і TP-08; дисципліни: TP-15…TP-17 і TP-18). Комбіновані сценарії розділено: один рядок — один кейс.
- **Кейси, готові до виконання в CI — майже виконано.** Окремий тест для TP-17 (404 `DISCIPLINE_NOT_FOUND`) і модульні тести TP-08 та TP-18 дописано. Зелений прогін у GitHub Actions: [CI на main після злиття PR #208](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/actions/runs/42194030916) (2026-11-06, завдання `build` і `frontend`, статус success); посилання додано за допомогою Claude Code після перегляду списку прогонів `gh run list`.

## Поза обсягом цього плану

- FR-002, FR-005, FR-006, FR-007, FR-009 — ще немає реалізації (AI-модуль, обмеження викладачів, напрямки).
- FR-008, FR-011 — парсер САЗ і SyncJob працюють як заглушка.
- FR-012 (автентифікація лише через Microsoft 365 SSO, перевірка домену пошти) — SSO ще не реалізовано, кейси додати після його появи.
- NFR PERF-001, PERF-002, REL-001, USE-001 — залежать від непідключених компонентів.

## Використання ШІ

- **Що створено/змінено:** чернетку цього тест-плану (структуру, формулювання кейсів, розподіл за власниками) підготовлено за допомогою Claude Code. Розділ «Зміни після взаємного огляду» і оновлення статусу кейсів TP-08 та TP-17 додано за допомогою Claude (Anthropic) за відгуком команди Rehab.
- **Як перевірено:** ID вимог звірено з `docs/requirements/requirements.md` і `rtm.md`; назви функцій, коди помилок і наявні автотести звірено з вихідним кодом у `src/` та `tests/`. Тести повторно не запускалися. Розподіл власників — пропозиція, команда має її підтвердити. Склад змін після огляду звірено з git-історією (`ba9499b`, `b58f2b6`, `3c15f37`) та диффом PR Дар'ї.

## Бонуси

### Тести з техніки тест-дизайну: таблиця переходів між станами плану

**Ділянка логіки.** Життєвий цикл статусу індивідуального плану (`PlanStatus`: `draft`, `submitted`, `awaiting_deanery`, `approved`) і три події API: редагування `PUT /plans/{id}`, видалення `DELETE /plans/{id}` та подання `POST /plans/{id}/submit`. Правило з FR-004 та AGENTS.md: редагувати, видаляти й подавати можна лише план у статусі `draft`, в інших статусах сервер відповідає 409. Подання валідного `draft` переводить його в `submitted`.

**Чому ця техніка.** Поведінка залежить від поточного стану й події, тому таблиця «стан × подія» гарантує, що жодне з 12 сполучень не пропущено. Раніше окремі приклади перевіряли лише частину з них (наприклад, `submitted` + PUT/DELETE у `test_submitted_plan_is_read_only`).

| ID | Стан до | Подія | Результат | Стан після |
|---|---|---|---|---|
| ST-01 | draft | PUT | 200 | draft |
| ST-02 | draft | DELETE | 204 | план видалено |
| ST-03 | draft | submit (валідний план) | 200 | submitted |
| ST-04 | submitted | PUT | 409 `PLAN_NOT_EDITABLE` | submitted |
| ST-05 | submitted | DELETE | 409 `PLAN_NOT_DELETABLE` | submitted |
| ST-06 | submitted | submit | 409 `PLAN_NOT_SUBMITTABLE` | submitted |
| ST-07 | awaiting_deanery | PUT | 409 `PLAN_NOT_EDITABLE` | awaiting_deanery |
| ST-08 | awaiting_deanery | DELETE | 409 `PLAN_NOT_DELETABLE` | awaiting_deanery |
| ST-09 | awaiting_deanery | submit | 409 `PLAN_NOT_SUBMITTABLE` | awaiting_deanery |
| ST-10 | approved | PUT | 409 `PLAN_NOT_EDITABLE` | approved |
| ST-11 | approved | DELETE | 409 `PLAN_NOT_DELETABLE` | approved |
| ST-12 | approved | submit | 409 `PLAN_NOT_SUBMITTABLE` | approved |
| ST-13 | draft | submit (план порушує правила) | 422 `PLAN_VALIDATION_FAILED` | draft |
| ST-14 | draft | withdraw | 409 `PLAN_NOT_WITHDRAWABLE` | draft |
| ST-15 | submitted | withdraw | 200 | draft |
| ST-16 | awaiting_deanery | withdraw | 409 `PLAN_NOT_WITHDRAWABLE` | awaiting_deanery |
| ST-17 | approved | withdraw | 409 `PLAN_NOT_WITHDRAWABLE` | approved |

**Відповідність тестів рядкам таблиці.** Файл `tests/test_plan_status_transitions.py`. ST-01…ST-12 та ST-14…ST-17 — це один параметризований тест `test_plan_status_transition`, де ID параметра збігається з ID рядка (`test_plan_status_transition[ST-04]` тощо). ST-13 — `test_submit_with_rule_violation_keeps_draft`. Один рядок таблиці дає один випадок.

**Примітка.** `submitted` позначає план, який студент обрав для прогнозу кредитів. Стани `awaiting_deanery` та `approved` зберігаються для наявних записів і задаються в тесті напряму в БД.

### Наскрізне приймання вибору актуального плану (#299)

Виконувати на фінальному SHA із цільовою PostgreSQL без MSW. Зафіксувати початкові кредити в профілі та прогноз у конструкторі для наступного року.

1. Зберегти дві чернетки на один рік. Переконатися, що обидві є в «Збережених планах», а прогноз лишився початковим.
2. Відкрити AI-пропозицію та переглянути списки до збереження. Після натискання «Зберегти чернетку» й повторного входу перевірити наявність плану, пояснень і альтернатив.
3. Вибрати «Зробити актуальним» в одній чернетці. Переконатися, що діалог пояснює вплив на прогноз. Перевірити `200 submitted` і позначку «Актуальний план» в «Індивідуальних планах». Друга чернетка має лишитися в «Збережених планах».
4. Спробувати зробити другу чернетку актуальною. Перевірити `409 ACTIVE_PLAN_ALREADY_EXISTS`, пояснення в інтерфейсі та доступність чернетки.
5. Повторно відкрити профіль і конструктор для наступного року. Звірити кредити академічної історії, вибраного плану та прогноз. Дисципліни, які вже є в історії, враховуються один раз.
6. Перевірити перегляд власного плану без права створювати нові й відхилення доступу до нього з іншого акаунта. Перевірити відсутність дії «Оновити з САЗ».

**Підтверджений прогін ручного сценарію.** 08.12.2026 на `main` (`1c3da2036a56e39e7ee6d3c1545b314cc37082a9`, після злиття #376) завдання `chromium-postgres` виконалося успішно. [Release acceptance E2E #30](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/actions/runs/48161401115/job/147814571583).

Сценарій #364 перевірив збереження двох ручних чернеток після перезавантаження, статус `submitted` в API й позначку «Актуальний план» у UI, відмову `409 ACTIVE_PLAN_ALREADY_EXISTS` для другої чернетки та перерахунок прогнозу. У тестовому наборі дві чернетки залишили прогноз на 4 ECTS. Після вибору першого плану профіль показав 14 ECTS, а прогноз наступного року з дисципліною кандидата — 18 ECTS. [Сценарій #364](../../tests/e2e/release-acceptance.cjs).

Прогін використав Chromium, FastAPI й PostgreSQL з підготовленою сесією студента. Перевірки Microsoft SSO, AI-чернетки й ручного проходження на конкретній ревізії Azure відстежуються в [#299](https://github.com/ukma-fin-ssdm-2026/YourPathUkma/issues/299).

**Використання ШІ (#293).** Codex додав кроки приймання вибору актуального плану. Очікувані результати звірено з API-контрактом і регресійними тестами.

**Запуск.** `pytest tests/test_plan_status_transitions.py -v`. Повний набір: `pytest -q --cov=src --cov-branch`, 297 passed, покриття 86 %. Перевірка чутливості: після тимчасового вимкнення перевірки статусу в `update_plan` падають ST-04, ST-07, ST-10.

**Використання ШІ.** Таблицю й тести створено за допомогою Claude Code; перевірено запуском pytest і ручним «вбиванням» перевірки статусу в обробнику (див. вище). Код має прочитати й зрозуміти учасник, який пояснюватиме бонус у відео.

### Виконуваний нефункціональний тест (SEC-001)

| Параметр | Значення |
|---|---|
| Вимога (Лаб 2) | SEC-001: доступ до збережених планів мають лише авторизовані власники акаунта |
| Поріг | 100 % спроб доступу до чужого плану завершуються відмовою (HTTP 403, `PLAN_FORBIDDEN`) |
| Виміряне значення | 100 з 100 спроб (100.0 %), прогін 2026-10-29 |
| Тест | `tests/test_nfr_sec001.py::test_sec001_foreign_plan_access_is_denied_in_all_attempts` |
| Команда запуску | `python -m pytest tests/test_nfr_sec001.py -v -s` |

**Використання ШІ.** Розділ відновлено з коміту `ae9ad42` за допомогою Claude Code після випадкового видалення; пояснення про журналювання в розділі «Тест-кейси» уточнено так само. Перевірено запуском тесту й пошуком записів у журнал аудиту в `src/api/routes/`.

## Використання ШІ — доказ приймання #293

Codex додав посилання на успішний прогін ручного сценарію та зафіксував межі перевірки. Результати звірено з асертами #364, висновок завдання й SHA — зі сторінкою GitHub Actions.
