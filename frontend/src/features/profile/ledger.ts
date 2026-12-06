// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: profile.test.tsx.
// Codex додав зарахування архівних PDF у профілі. Перевірка: profile.test.tsx.
import type { AcademicCategory, AcademicRecord, AcademicYear, DeaneryDocument } from "../../api/types";

export interface LedgerRow {
  normative: number;
  professional: number;
  free_choice: number;
  empty: number;
}

export function sumByCategory(records: AcademicRecord[]): Record<AcademicCategory, number> {
  const totals: Record<AcademicCategory, number> = {
    normative: 0,
    professional: 0,
    free_choice: 0,
  };
  for (const record of records) totals[record.category] += record.credits;
  return totals;
}

export function mergeArchivedCredits(history: AcademicYear[], documents: DeaneryDocument[], firstYear: number) {
  const start = Math.min(
    firstYear,
    ...history.map((year) => year.academic_year - year.course_year + 1),
    ...documents.map((document) => document.academic_year),
  );
  const years = new Map(history.map((year) => [year.academic_year, { ...year, records: [...year.records] }]));
  const original = history.flatMap((year) => year.records);
  // Сервер уже додає історію до підсумків. Тут враховуємо лише рядки PDF, відсутні в історії.
  const additions: AcademicRecord[] = [];
  const taken = new Set(original.filter((record) => record.course_id != null).map((record) => `${record.course_id}:${record.trimester}`));

  for (const document of documents) {
    const academicYear = document.academic_year;
    const courseYear = academicYear - start + 1;
    const year = years.get(academicYear) ?? { academic_year: academicYear, course_year: courseYear, records: [], total_credits: 0 };
    for (const row of document.parse_rows ?? document.normative_courses) {
      const { course_id, trimester, credits } = row;
      if (course_id == null || credits == null || (trimester !== 1 && trimester !== 2 && trimester !== 3)) continue;
      if ("error" in row && row.error) continue;
      const key = `${course_id}:${trimester}`;
      if (taken.has(key)) continue;
      const category = "category" in row ? row.category : undefined;
      if (!category && "component" in row && row.component !== "normative") continue;
      const record: AcademicRecord = {
        id: -year.records.length - 1, academic_year: academicYear, course_year: courseYear,
        course_id, title: row.raw_title, trimester, credits, category: category ?? "normative",
        source: "deanery_document", verified: false,
      };
      year.records.push(record);
      additions.push(record);
      taken.add(key);
    }
    years.set(academicYear, year);
  }

  return {
    years: [...years.values()].map((year) => ({
      ...year,
      course_year: year.academic_year - start + 1,
      total_credits: year.records.reduce((total, record) => total + record.credits, 0),
    })),
    added: sumByCategory(additions),
  };
}

/**
 * Скільки клітинок кожної категорії в рядку року (1 клітинка = 1 кредит).
 * Межі категорій рахуються накопичувально, щоб дробові кредити не губились при округленні.
 */
export function buildLedgerRow(records: AcademicRecord[], perYear = 60): LedgerRow {
  const totals = sumByCategory(records);
  const cap = (value: number) => Math.min(perYear, Math.round(value));
  const normativeEnd = cap(totals.normative);
  const professionalEnd = Math.max(normativeEnd, cap(totals.normative + totals.professional));
  const freeEnd = Math.max(
    professionalEnd,
    cap(totals.normative + totals.professional + totals.free_choice),
  );
  return {
    normative: normativeEnd,
    professional: professionalEnd - normativeEnd,
    free_choice: freeEnd - professionalEnd,
    empty: perYear - freeEnd,
  };
}
