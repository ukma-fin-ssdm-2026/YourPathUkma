"""Використання ШІ: Codex додав регресію DOCX для #290."""

from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient
from sqlalchemy import delete

from src.api.main import app
from src.db.base import normalize_text
from src.db.enums import CourseKind, DocumentMimeType, SyncInitiator, SyncJobStatus, SyncSource, Trimester
from src.db.models.admin import SyncJob
from src.db.models.catalog import Course
from src.db.models.history import AcademicRecord
from src.db.session import session_factory
from src.services.deanery_parser import extract_document


def test_docx_preserves_distinct_periods_and_zero_hours():
    rows = [
        ["№", "Назва", "Осінь", "Весна", "ДПВС"],
        ["1. Обов’язкові освітні компоненти"],
        ["1", "Дисципліна", "0/2", "", "4/3,5"],
        ["Разом:", "", "0/2", "", "4/3,5"],
        ["2. Вибіркові освітні компоненти"],
        ["2", "Вибіркова дисципліна", "", "2/3", ""],
    ]
    year, rows = extract_document(make_docx(rows), DocumentMimeType.DOCX)
    assert year == 2024
    assert [(row.trimester, row.credits, row.weekly_hours) for row in rows] == [(1, 2, 0), (3, 3.5, 4), (2, 3, 2)]
    assert rows[-1].component == "elective"


def make_docx(rows, year=2024):
    table = "".join(
        "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{cell}</w:t></w:r></w:p></w:tc>" for cell in row) + "</w:tr>"
        for row in rows
    )
    source = BytesIO()
    with ZipFile(source, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{year}–{year + 1} н.р.</w:t></w:r></w:p>"
            f"<w:tbl>{table}</w:tbl></w:body></w:document>",
        )
    return source.getvalue()


def test_deanery_upload_and_retry_reads_docx():
    rows = [
        ["№", "Назва", "Осінь", "Весна", "ДПВС"],
        ["1. Обов’язкові освітні компоненти"],
        ["1", "Функціональне програмування", "4/5", "", ""],
        ["2", "Неіснуюча дисципліна", "", "", "4/3"],
    ]
    client = TestClient(app)
    content = make_docx(rows, year=2030)
    path = "/api/v1/deanery-documents"
    response = client.post(
        path,
        files={
            "file": (
                "План.docx",
                content,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"academic_year": 2030},
    )
    assert response.status_code == 202
    document_path = response.headers["Location"]
    first = client.get(document_path).json()
    assert first["parse_status"] == "failed"
    assert first["parse_rows"][0]["course_id"] is None
    assert first["parse_rows"][0]["error"]
    assert first["parse_rows"][1]["error"]
    assert client.post(f"{document_path}/retry").status_code == 202
    assert client.get(document_path).json()["parse_rows"] == first["parse_rows"]
    assert client.get(f"{document_path}/file").content == content
    assert client.delete(document_path).status_code == 204


def test_real_pdf_template_through_api():
    content = (Path(__file__).parent / "fixtures/deanery/plan-2024-anonymized.pdf").read_bytes()
    year, rows = extract_document(content, DocumentMimeType.PDF)
    assert year == 2024
    assert len(rows) == 16
    assert all(row.error is None for row in rows)
    groups = {}
    for row in rows:
        groups.setdefault(row.raw_title, []).append(row)
    assert len(groups) == 11
    periods = {1: "Осінь", 2: "Весна", 3: "Літо"}
    with session_factory()() as db:
        job = SyncJob(source=SyncSource.SAZ_CATALOG, initiator=SyncInitiator.ADMIN, status=SyncJobStatus.SUCCEEDED)
        db.add(job)
        db.flush()
        job_id = job.id
        courses = [
            Course(
                saz_code=f"deanery-test-{index}",
                last_sync_job_id=job_id,
                title=title,
                title_normalized=normalize_text(title),
                recommended_year=2,
                kind=CourseKind.NORMATIVE,
                credits=entries[0].credits,
                trimester=Trimester.from_number(entries[0].trimester),
                semesters=[{"season": periods[row.trimester], "credits": row.credits} for row in entries],
            )
            for index, (title, entries) in enumerate(groups.items())
        ]
        first = courses[0]
        duplicate = Course(
            saz_code="deanery-test-duplicate",
            title=first.title,
            title_normalized=first.title_normalized,
            recommended_year=first.recommended_year,
            kind=first.kind,
            credits=first.credits,
            trimester=first.trimester,
            semesters=first.semesters,
            last_sync_job_id=job_id,
        )
        db.add_all([*courses, duplicate])
        db.flush()
        preferred_id = first.id
        duplicate_id = duplicate.id
        course_ids = {course.id for course in courses}
        db.commit()
    client = TestClient(app)
    document_id = None
    try:
        upload = client.post(
            "/api/v1/deanery-documents",
            files={"file": ("План.pdf", content, "application/pdf")},
            data={"academic_year": 2024},
        )
        assert upload.status_code == 202
        document_id = upload.json()["id"]
        location = upload.headers["Location"]
        doc = client.get(location).json()
        assert doc["parse_status"] == "failed"
        for index, row in enumerate(doc["parse_rows"]):
            if len(row["candidates"]) > 1:
                assert {candidate["course_id"] for candidate in row["candidates"]} == {preferred_id, duplicate_id}
                invalid = client.put(f"{location}/rows/{index}/match", json={"course_id": 101})
                assert invalid.status_code == 422
                choice = client.put(f"{location}/rows/{index}/match", json={"course_id": preferred_id})
                assert choice.status_code == 200, choice.text
        doc = client.get(location).json()
        assert doc["parse_status"] == "parsed", doc["parse_error"]
        normative = doc["normative_courses"]
        assert len(normative) == 16
        assert {row["course_id"] for row in normative} == course_ids
        assert [sum(row["credits"] for row in normative if row["trimester"] == period) for period in (1, 2, 3)] == [
            26,
            25,
            6,
        ]
    finally:
        with session_factory()() as db:
            if document_id is not None:
                db.execute(delete(AcademicRecord).where(AcademicRecord.document_id == document_id))
            db.commit()
        if document_id is not None:
            client.delete(f"/api/v1/deanery-documents/{document_id}")
        with session_factory()() as db:
            db.execute(delete(Course).where(Course.id.in_(course_ids | {duplicate_id})))
            db.execute(delete(SyncJob).where(SyncJob.id == job_id))
            db.commit()
