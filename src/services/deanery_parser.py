"""Extract the deanery's named semester columns.

Використання ШІ: Codex реалізував витягування #290.
"""

import re
from dataclasses import dataclass
from io import BytesIO
from zipfile import ZipFile

import pdfplumber
from lxml import etree

from ..db.enums import DocumentMimeType

WORD = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
PERIODS = {"осінь": 1, "весна": 2, "дпвс": 3, "літо": 3}
PAIR = re.compile(r"(\d+(?:[.,]\d)?)\s*/\s*(\d+(?:[.,]\d)?)")
YEAR = re.compile(r"\b(20\d\d)\s*[-–—/]\s*(20\d\d)\b")


class DocumentError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedRow:
    raw_title: str
    trimester: int | None
    credits: float | None
    weekly_hours: float | None
    raw_row: str
    error: str | None = None
    component: str = "normative"
    saz_code: str | None = None


def _pdf(content):
    with pdfplumber.open(BytesIO(content)) as pdf:
        if len(pdf.pages) > 50:
            raise DocumentError("Документ має більше 50 сторінок")
        pages = [page.extract_text() or "" for page in pdf.pages]
        if any(page.images and not text.strip() for page, text in zip(pdf.pages, pages, strict=True)):
            raise DocumentError("PDF містить скан без текстового шару")
        text = "\n".join(pages)
        if not text.strip():
            raise DocumentError("PDF без текстового шару. Завантажте текстовий PDF або DOCX")
        return text, [table for page in pdf.pages for table in page.extract_tables()]


def _docx(content):
    with ZipFile(BytesIO(content)) as archive:
        entry = archive.getinfo("word/document.xml")
        if entry.file_size > 10 * 1024 * 1024:
            raise DocumentError("Таблиця DOCX завелика")
        root = etree.fromstring(archive.read(entry), parser=etree.XMLParser(resolve_entities=False, no_network=True))
    tables = []
    for table in root.xpath("./w:body/w:tbl", namespaces=WORD):
        rows = []
        for row in table.xpath("./w:tr", namespaces=WORD):
            cells = []
            for cell in row.xpath("./w:tc", namespaces=WORD):
                cells.append(" ".join(cell.xpath(".//w:t/text()", namespaces=WORD)))
                span = cell.xpath("./w:tcPr/w:gridSpan/@w:val", namespaces=WORD)
                cells.extend([None] * (min(int(span[0]), 20) - 1) if span else [])
            rows.append(cells)
        tables.append(rows)
    text = "\n".join(
        "".join(p.xpath(".//w:t/text()", namespaces=WORD)) for p in root.xpath("./w:body/w:p", namespaces=WORD)
    )
    return text, tables


def _table_rows(tables):
    periods, title_column, code_column, component = {}, None, None, None
    totals, section_totals = {}, {}
    for table in tables:
        for row in table:
            cells = [" ".join((cell or "").split()) for cell in row]
            labels = [cell.casefold() for cell in cells]
            header = {i: PERIODS[label] for i, label in enumerate(labels) if label in PERIODS}
            if set(header.values()) == {1, 2, 3}:
                title_column = next((i for i, label in enumerate(labels) if label.startswith("назва")), None)
                code_column = next(
                    (i for i, label in enumerate(labels) if label in {"код", "код саз", "код дисципліни"}), None
                )
                periods = header
                continue
            if title_column is None or not any(cells):
                continue
            first = labels[0]
            if "обов" in first and "освітні компоненти" in first:
                if component != "normative":
                    section_totals = {}
                component = "normative"
                continue
            if "вибірков" in first:
                if component != "elective":
                    section_totals = {}
                component = "elective"
                continue
            if component and first.startswith(("разом", "всього за семестр")):
                expected = section_totals if first.startswith("разом") else totals
                for index, period in periods.items():
                    pair = PAIR.fullmatch(cells[index]) if index < len(cells) else None
                    if pair and abs(float(pair[2].replace(",", ".")) - expected.get(period, 0)) > 1e-6:
                        yield ParsedRow(
                            "",
                            period,
                            None,
                            None,
                            " | ".join(cells),
                            "Сума кредитів рядків не збігається з підсумком триместру",
                        )
                continue
            if not component or first.startswith(("всього", "тижневі")):
                continue
            if not re.fullmatch(r"\d+[.)]?", first) and not any(cells[title_column:]):
                continue
            raw = " | ".join(cells)
            title = cells[title_column] if title_column < len(cells) else ""
            code = cells[code_column] if code_column is not None and code_column < len(cells) else None
            values = [
                (period, cells[index])
                for index, period in periods.items()
                if index < len(cells) and cells[index] not in {"", "-", "–", "—"}
            ]
            if not title or not values:
                yield ParsedRow(title, None, None, None, raw, "Бракує назви або даних за триместр", component, code)
                continue
            for period, value in values:
                pair = PAIR.fullmatch(value)
                if not pair:
                    yield ParsedRow(title, period, None, None, raw, "Очікується формат години/кредити", component, code)
                    continue
                hours, credits = (float(part.replace(",", ".")) for part in pair.groups())
                if not 0 < credits <= 240 or not 0 <= hours <= 168 or len(title) > 300:
                    yield ParsedRow(
                        title, period, None, None, raw, "Некоректні кредити, години або назва", component, code
                    )
                    continue
                section_totals[period] = section_totals.get(period, 0) + credits
                totals[period] = totals.get(period, 0) + credits
                yield ParsedRow(title, period, credits, hours, raw, component=component, saz_code=code)


def extract_document(content: bytes, mime_type: DocumentMimeType) -> tuple[int | None, list[ParsedRow]]:
    text, tables = _pdf(content) if mime_type == DocumentMimeType.PDF else _docx(content)
    years = {(int(start), int(end)) for start, end in YEAR.findall(text)}
    if years and (len(years) != 1 or any(end != start + 1 for start, end in years)):
        raise DocumentError("Не вдалося однозначно визначити навчальний рік")
    return (next(iter(years))[0] if years else None), list(_table_rows(tables))
