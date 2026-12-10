"""
Ліміти кредитів на рік, досяжність 240 за 4 роки й обов'язкові документи деканату (API).

Правила: максимум 62,5 кр. на рік, на 4 курсі типово 60 (62,5 за перемикачем), «не наздогнати» дає помилку
CREDITS_CATCH_UP_IMPOSSIBLE, а для плану на курс Y потрібні документи деканату за кожен курс 1…Y.

Використання ШІ: файл створено за допомогою Claude Code. Перевірка: pytest на SQLite, ruff.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session
from test_weekly_workload import course

from src.api.main import app
from src.api.routes import ai
from src.db import enums
from src.db.models.deanery import DeaneryPlanDocument, NormativeCourseEntry
from src.db.models.history import AcademicRecord
from src.db.models.plans import IndividualPlan
from src.db.models.users import StudentProfile
from src.db.session import get_db, session_factory
from src.services import plan_rules

STUDENT = 42
YEAR = 2029  # рік плану; курс k має документ за YEAR − (course − k)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("DEANERY_DOCUMENTS_REQUIRED", "1")
    engine = session_factory()().get_bind()
    with engine.connect() as connection:
        tx = connection.begin()
        if connection.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN")
        try:
            with Session(connection, join_transaction_mode="create_savepoint") as db:
                # Демо-дані студента не мають впливати на облік кредитів у цих тестах
                for model in (IndividualPlan, DeaneryPlanDocument, AcademicRecord):
                    db.execute(delete(model).where(model.student_id == STUDENT))
                db.flush()
                app.dependency_overrides[get_db] = lambda: db
                try:
                    yield TestClient(app), db
                finally:
                    app.dependency_overrides.pop(get_db, None)
        finally:
            tx.rollback()


def set_course(db, year):
    db.get(StudentProfile, STUDENT).course_year = year


def elective(db, code):
    c = course(db, code, hours=10)
    c.program_categories = [{"name": db.get(StudentProfile, STUDENT).specialty, "type": "Професійно-орієнтована"}]
    return c


def deanery_document(db, year, credits=0.0):
    """Розпізнаний документ деканату за навчальний рік; `credits` це нормативні кредити року."""
    doc = DeaneryPlanDocument(
        student_id=STUDENT,
        academic_year=year,
        content=b"x",
        size_bytes=1,
        original_filename=f"plan-{year}.pdf",
        mime_type=enums.DocumentMimeType.PDF,
        sha256="a" * 64,
        parse_status=enums.DocumentParseStatus.PARSED,
    )
    if credits:
        doc.normative_courses = [
            NormativeCourseEntry(
                raw_title=f"Нормативна {year}", credits=credits, weekly_hours=5, trimester=enums.Trimester.AUTUMN
            )
        ]
    db.add(doc)
    db.flush()
    return doc


def earned(db, year, course_year, credits):
    """Кредити, зараховані за минулий рік (історія з документа деканату)."""
    db.add(
        AcademicRecord(
            student_id=STUDENT,
            academic_year=year,
            course_year=course_year,
            title=f"Пройдене {year}",
            credits=credits,
            trimester=enums.Trimester.AUTUMN,
            category=enums.AcademicCategory.NORMATIVE,
            source=enums.RecordSource.DEANERY_DOCUMENT,
            verified=True,
        )
    )
    db.flush()


def history_documents(db, course_year, previous_credits):
    """Документи й кредити за всі курси до `course_year` (рівномірно не обов'язково: беремо задані суми)."""
    for k, credits in enumerate(previous_credits, start=1):
        year = YEAR - (course_year - k)
        deanery_document(db, year)
        earned(db, year, k, credits)


def payload(c, course_year, allow_extended=False):
    body = {
        "academic_year": YEAR,
        "course": course_year,
        "items": [
            {
                "course_id": c.id,
                "title": c.title,
                "trimester": 1,
                "credits": float(c.credits),
                "is_free_elective": False,
            }
        ],
    }
    if course_year != 4:
        body["load_levels"] = {"autumn": "medium", "spring": "medium", "summer": "medium"}
    if allow_extended:
        body["allow_extended_credits"] = True
    return body


def validate(client, body):
    response = client.post("/api/v1/plans/validate", json=body)
    assert response.status_code == 200
    data = response.json()
    return {e["code"]: e["message"] for e in data["errors"]}, {w["code"]: w["message"] for w in data["warnings"]}


# ---------- обов'язкові документи ----------


def test_plan_needs_documents_for_every_course(api):
    client, db = api
    set_course(db, 3)
    errors, _ = validate(client, payload(elective(db, "doc-missing"), 3))
    assert "DEANERY_DOCUMENT_REQUIRED" in errors
    response = client.post("/api/v1/plans", json=payload(elective(db, "doc-missing-2"), 3))
    assert response.status_code == 422
    messages = " ".join(d["message"] for d in response.json()["details"])
    assert "DEANERY_DOCUMENT_REQUIRED" in messages
    # назвали всі три роки: 1, 2 курс (історія) і 3 курс (нормативні цього року)
    assert "за 1 курс (2027/2028" in messages and "за 2 курс (2028/2029" in messages
    assert "за 3 курс (2029/2030" in messages


def test_missing_only_one_year_names_that_year(api):
    client, db = api
    set_course(db, 3)
    deanery_document(db, YEAR)  # цього року є, історії за 1 і 2 курс немає
    deanery_document(db, YEAR - 1)
    response = client.post("/api/v1/plans", json=payload(elective(db, "doc-one"), 3))
    messages = [d["message"] for d in response.json()["details"] if "DEANERY_DOCUMENT_REQUIRED" in d["message"]]
    assert len(messages) == 1 and "за 1 курс (2027/2028" in messages[0]


def test_all_documents_present_allows_saving(api):
    client, db = api
    set_course(db, 3)
    history_documents(db, 3, [57, 57])
    deanery_document(db, YEAR, credits=60)
    response = client.post("/api/v1/plans", json=payload(elective(db, "doc-ok"), 3))
    assert response.status_code == 201


def test_documents_requirement_can_be_switched_off_for_development(api, monkeypatch):
    client, db = api
    set_course(db, 3)
    monkeypatch.setenv("DEANERY_DOCUMENTS_REQUIRED", "0")
    errors, _ = validate(client, payload(elective(db, "doc-off"), 3))
    assert "DEANERY_DOCUMENT_REQUIRED" not in errors


# ---------- ліміт кредитів на рік ----------


@pytest.mark.parametrize("normative, exceeded", [(52.0, False), (57.5, False), (58.0, True)])
def test_year_cap_is_62_5_for_second_and_third_course(api, normative, exceeded):
    # до нормативних додається вибіркова на 5 кр.: підсумок року 57, 62,5 (межа) і 63
    client, db = api
    set_course(db, 3)
    history_documents(db, 3, [60, 60])
    deanery_document(db, YEAR, credits=normative)
    errors, _ = validate(client, payload(elective(db, f"cap-{normative}"), 3))
    assert ("YEAR_CREDITS_EXCEEDED" in errors) == exceeded


@pytest.mark.parametrize("normative, flag, code", [(55.0, False, None), (60.0, False, "YEAR_CREDITS_EXCEEDED")])
def test_fourth_year_default_cap_is_60(api, normative, flag, code):
    client, db = api
    set_course(db, 4)
    history_documents(db, 4, [60, 60, 60])
    deanery_document(db, YEAR, credits=normative)
    errors, _ = validate(client, payload(elective(db, f"cap4-{normative}"), 4, flag))
    # план додає 5 кр. до нормативних: 55 + 5 = 60 (межа), 60 + 5 = 65 (понад ліміт)
    assert ("YEAR_CREDITS_EXCEEDED" in errors) == (code is not None)


def test_fourth_year_switch_raises_cap_to_62_5_but_not_above(api):
    client, db = api
    set_course(db, 4)
    history_documents(db, 4, [60, 60, 60])
    deanery_document(db, YEAR, credits=57.5)  # + 5 кр. вибіркової = 62,5
    errors, _ = validate(client, payload(elective(db, "switch-a"), 4))
    assert "YEAR_CREDITS_EXCEEDED" in errors and "перемикач" in errors["YEAR_CREDITS_EXCEEDED"]
    errors, _ = validate(client, payload(elective(db, "switch-b"), 4, allow_extended=True))
    assert "YEAR_CREDITS_EXCEEDED" not in errors
    db.query(DeaneryPlanDocument).filter_by(student_id=STUDENT, academic_year=YEAR).delete()
    deanery_document(db, YEAR, credits=58.0)  # 63 кр.: навіть із перемикачем забагато
    errors, _ = validate(client, payload(elective(db, "switch-c"), 4, allow_extended=True))
    assert "YEAR_CREDITS_EXCEEDED" in errors


# ---------- досяжність 240 ----------


def test_catch_up_example_from_the_requirements(api):
    """Перший рік 57, на другому лише 56: далі потрібно 63,5 кр. на рік, а максимум 62,5."""
    client, db = api
    set_course(db, 2)
    history_documents(db, 2, [57])
    deanery_document(db, YEAR, credits=51)  # + 5 кр. вибіркової = 56
    errors, _ = validate(client, payload(elective(db, "catchup-a"), 2))
    message = errors["CREDITS_CATCH_UP_IMPOSSIBLE"]
    assert "63,5" in message and "мегамозок" in message and "щонайменше 2 кр." in message
    assert "ми за вас переживаємо" in message


def test_catch_up_boundary_57_then_58_is_reachable_with_warning(api):
    client, db = api
    set_course(db, 2)
    history_documents(db, 2, [57])
    deanery_document(db, YEAR, credits=53)  # 58 кр.: лишається 125 на 2 роки = 62,5
    errors, warnings = validate(client, payload(elective(db, "catchup-b"), 2))
    assert "CREDITS_CATCH_UP_IMPOSSIBLE" not in errors
    assert "HIGH_FUTURE_CREDITS_AVERAGE" in warnings  # 62,5 вище за типові 60


def test_catch_up_57_after_57_is_not_enough(api):
    client, db = api
    set_course(db, 2)
    history_documents(db, 2, [57])
    deanery_document(db, YEAR, credits=52)  # 57 кр.: 126 на 2 роки = 63
    errors, _ = validate(client, payload(elective(db, "catchup-c"), 2))
    assert "CREDITS_CATCH_UP_IMPOSSIBLE" in errors


def test_comfortable_plan_has_no_catch_up_issue(api):
    client, db = api
    set_course(db, 2)
    history_documents(db, 2, [60])
    deanery_document(db, YEAR, credits=55)  # 60 кр.: лишається 120 на 2 роки = 60
    errors, warnings = validate(client, payload(elective(db, "catchup-d"), 2))
    assert "CREDITS_CATCH_UP_IMPOSSIBLE" not in errors and "HIGH_FUTURE_CREDITS_AVERAGE" not in warnings


def test_catch_up_is_skipped_when_earlier_documents_are_missing(api):
    """Без історії E занижене: замість «не наздогнати» студент бачить вимогу завантажити документ."""
    client, db = api
    set_course(db, 2)
    deanery_document(db, YEAR, credits=51)
    errors, _ = validate(client, payload(elective(db, "catchup-e"), 2))
    assert "DEANERY_DOCUMENT_REQUIRED" in errors and "CREDITS_CATCH_UP_IMPOSSIBLE" not in errors


# ---------- 4 курс: рівно 240 ----------


def test_fourth_year_remaining_above_62_5_is_impossible(api):
    client, db = api
    set_course(db, 4)
    history_documents(db, 4, [60, 55, 55])  # 170, лишилось 70
    deanery_document(db, YEAR, credits=30)
    errors, _ = validate(client, payload(elective(db, "final-a"), 4, allow_extended=True))
    assert "CREDITS_CATCH_UP_IMPOSSIBLE" in errors


def test_fourth_year_remaining_61_needs_the_switch(api):
    client, db = api
    set_course(db, 4)
    history_documents(db, 4, [60, 60, 59])  # 179, лишилось 61
    deanery_document(db, YEAR, credits=30)
    errors, _ = validate(client, payload(elective(db, "final-b"), 4))
    assert "EXTENDED_CREDITS_REQUIRED" in errors
    errors, _ = validate(client, payload(elective(db, "final-c"), 4, allow_extended=True))
    assert "EXTENDED_CREDITS_REQUIRED" not in errors


def test_fourth_year_below_240_warns_that_exactly_240_is_required(api):
    client, db = api
    set_course(db, 4)
    history_documents(db, 4, [60, 60, 60])  # 180, лишилось 60
    deanery_document(db, YEAR, credits=30)  # 30 + 5 = 35, не вистачає 25
    _, warnings = validate(client, payload(elective(db, "final-d"), 4))
    assert "рівно 240" in warnings["PROGRAM_CREDITS_BELOW_TARGET"]


# ---------- подання та збереження прапорця ----------


def test_submit_reports_missing_documents_and_unreachable_total(api, monkeypatch):
    client, db = api
    set_course(db, 2)
    monkeypatch.setenv("DEANERY_DOCUMENTS_REQUIRED", "0")  # чернетку зберігаємо без документів
    c = elective(db, "submit-a")
    plan_id = client.post("/api/v1/plans", json=payload(c, 2)).json()["id"]

    monkeypatch.setenv("DEANERY_DOCUMENTS_REQUIRED", "1")
    response = client.post(f"/api/v1/plans/{plan_id}/submit")
    assert response.status_code == 422
    assert "DEANERY_DOCUMENT_REQUIRED" in " ".join(d["message"] for d in response.json()["details"])

    history_documents(db, 2, [57])
    deanery_document(db, YEAR, credits=51)  # 56 кр. за рік
    response = client.post(f"/api/v1/plans/{plan_id}/submit")
    assert response.status_code == 422
    assert "CREDITS_CATCH_UP_IMPOSSIBLE" in " ".join(d["message"] for d in response.json()["details"])


def test_submit_succeeds_when_the_total_is_reachable(api):
    client, db = api
    set_course(db, 2)
    history_documents(db, 2, [60])
    deanery_document(db, YEAR, credits=55)
    plan_id = client.post("/api/v1/plans", json=payload(elective(db, "submit-b"), 2)).json()["id"]
    assert client.post(f"/api/v1/plans/{plan_id}/submit").status_code == 200


def test_allow_extended_credits_is_stored_for_fourth_year_only(api):
    client, db = api
    set_course(db, 4)
    history_documents(db, 4, [60, 60, 60])
    deanery_document(db, YEAR, credits=30)
    created = client.post("/api/v1/plans", json=payload(elective(db, "flag-a"), 4, allow_extended=True)).json()
    assert created["allow_extended_credits"] is True
    assert client.get(f"/api/v1/plans/{created['id']}").json()["allow_extended_credits"] is True
    plain = client.post("/api/v1/plans", json=payload(elective(db, "flag-b"), 4)).json()
    assert plain["allow_extended_credits"] is False


def test_allow_extended_credits_is_ignored_outside_fourth_year(api):
    client, db = api
    set_course(db, 3)
    history_documents(db, 3, [60, 60])
    deanery_document(db, YEAR, credits=30)
    created = client.post("/api/v1/plans", json=payload(elective(db, "flag-c"), 3, allow_extended=True)).json()
    assert created["allow_extended_credits"] is False


# ---------- запуск AI ----------


def test_ai_generation_does_not_start_without_documents(api, monkeypatch):
    client, db = api
    set_course(db, 3)
    monkeypatch.setattr(ai, "generation_available", lambda: True)
    response = client.post("/api/v1/plan-generations", json={"academic_year": YEAR, "direction_ids": [1]})
    assert response.status_code == 422
    assert response.json()["code"] == "DEANERY_DOCUMENT_REQUIRED"


# ---------- чисті правила ----------


@pytest.mark.parametrize(
    "course_year, before, year, errors, warnings",
    [
        (2, 57, 56, ["CREDITS_CATCH_UP_IMPOSSIBLE"], []),  # 127 / 2 = 63,5
        (2, 57, 57, ["CREDITS_CATCH_UP_IMPOSSIBLE"], []),  # 126 / 2 = 63
        (2, 57, 58, [], ["HIGH_FUTURE_CREDITS_AVERAGE"]),  # 125 / 2 = 62,5: межа досяжна, але понад типові 60
        (2, 60, 60, [], []),  # 120 / 2 = 60
        (3, 114, 62.5, ["CREDITS_CATCH_UP_IMPOSSIBLE"], []),  # 240 − 114 − 62,5 = 63,5 > 62,5 на останній рік
        (3, 120, 60, [], []),  # 60 / 1 = 60
        (4, 180, 30, [], []),  # залишок 60 вміщається в ліміт
        (4, 170, 60, ["CREDITS_CATCH_UP_IMPOSSIBLE"], []),  # залишок 70
        (4, 178, 60, ["EXTENDED_CREDITS_REQUIRED"], []),  # залишок 62 без перемикача
    ],
)
def test_catch_up_rule_table(course_year, before, year, errors, warnings):
    found_errors, found_warnings = plan_rules.check_catch_up(course_year, before, year)
    assert [v.code for v in found_errors] == errors
    assert [v.code for v in found_warnings] == warnings


def test_catch_up_message_says_how_many_credits_to_add():
    (error,), _ = plan_rules.check_catch_up(2, 57, 56)
    assert "63,5" in error.message and "щонайменше 2 кр." in error.message


def test_required_document_years_follow_the_course():
    assert plan_rules.required_document_years(2029, 2) == [(1, 2028), (2, 2029)]
    assert plan_rules.required_document_years(2029, 4) == [(1, 2026), (2, 2027), (3, 2028), (4, 2029)]
    assert plan_rules.check_required_documents(2029, 2, {2028, 2029}) == []


@pytest.mark.parametrize("course_year", [0, 5, -1, 1000])
def test_required_document_years_rejects_a_course_outside_the_program(course_year):
    with pytest.raises(ValueError):
        plan_rules.required_document_years(2029, course_year)
