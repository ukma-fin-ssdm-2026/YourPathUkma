// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: plan.test.ts.
// Чиста логіка плану без React: UI лише показує її результат. Остаточні правила перевіряє сервер.
// Використання ШІ: Codex додав заміну з перевіркою триместру й дублікатів. Перевірка: Vitest.
// Використання ШІ: Claude Code додав allow_extended_credits (ліміт 4 курсу). Перевірка: Vitest.
import type { Discipline, LoadLevel, LoadLevels, PlanAlternative, PlanItem } from "../../api/types";
import { trimesterKey, type Trimester } from "../../lib/trimester";

export const MAX_ITEMS = 30;
export const FREE_LIMIT = 25;
export const MIN_YEAR_CREDITS = 57;

export interface BuilderPlan {
  academic_year: number;
  course: 2 | 3 | 4;
  load_levels: Required<LoadLevels>;
  /** Лише 4 курс: деканат дозволив до 62,5 кр. на рік замість типових 60. */
  allow_extended_credits?: boolean;
  items: PlanItem[];
}

/** Стеля годин на тиждень для обраного рівня: низьке < 20, середнє < 23, високе ≤ 25 (як на сервері). */
export const LEVEL_CEILING: Record<LoadLevel, number> = { low: 20, medium: 23, high: 25 };
export const LEVEL_NAME: Record<LoadLevel, string> = { low: "низьке", medium: "середнє", high: "високе" };

export function exceedsLevel(level: LoadLevel, hoursPerWeek: number): boolean {
  return level === "high" ? hoursPerWeek > LEVEL_CEILING.high : hoursPerWeek >= LEVEL_CEILING[level];
}

/** Години на тиждень, які дисципліна додає по триместрах (лише відомі). */
export function addedHours(discipline: Discipline): Partial<Record<Trimester, number>> {
  const hours: Partial<Record<Trimester, number>> = {};
  for (const offering of discipline.offerings ?? []) {
    if (offering.weekly_hours == null) continue;
    const key = offering.trimester as Trimester;
    hours[key] = (hours[key] ?? 0) + offering.weekly_hours;
  }
  return hours;
}

/**
 * Повідомлення, чому дисципліну не можна додати: вона перевищить рівень навантаження, обраний для триместру.
 * `knownHours` береться з останньої перевірки сервера (вибрані плюс нормативні години).
 */
export function levelBlock(
  plan: BuilderPlan,
  discipline: Discipline,
  knownHours: Partial<Record<Trimester, number>>,
): string | null {
  for (const [key, extra] of Object.entries(addedHours(discipline))) {
    const trimester = Number(key) as Trimester;
    const level = plan.load_levels[trimesterKey(trimester)];
    if (exceedsLevel(level, (knownHours[trimester] ?? 0) + extra)) {
      return (
        `Дисципліна перевищить обране навантаження (${LEVEL_NAME[level]}, ` +
        `${level === "high" ? "не більше" : "менше"} ${LEVEL_CEILING[level]} год на тиждень). ` +
        "Оберіть вищий рівень для цього триместру."
      );
    }
  }
  return null;
}

export type AddBlock = "duplicate" | "limit" | "normative";

export function isFreeElective(discipline: Discipline): boolean {
  return discipline.credit_category === "free_choice";
}

export function toPlanItem(discipline: Discipline): PlanItem {
  return {
    course_id: discipline.id,
    title: discipline.title,
    trimester: discipline.trimester,
    credits: discipline.credits,
    is_free_elective: isFreeElective(discipline),
  };
}

export function canAdd(
  plan: BuilderPlan,
  discipline: Discipline,
): { ok: true } | { ok: false; reason: AddBlock } {
  if (discipline.discipline_type === "normative") return { ok: false, reason: "normative" };
  if (plan.items.some((item) => item.course_id === discipline.id))
    return { ok: false, reason: "duplicate" };
  const itemCount = discipline.semester_mode === "continuation" ? (discipline.offerings?.length ?? 1) : 1;
  if (plan.items.length + itemCount > MAX_ITEMS) return { ok: false, reason: "limit" };
  return { ok: true };
}

export function blockMessage(reason: AddBlock): string {
  switch (reason) {
    case "duplicate":
      return "Ця дисципліна вже в плані";
    case "limit":
      return `У плані може бути не більше ${MAX_ITEMS} дисциплін`;
    case "normative":
      return "Нормативні дисципліни додає деканат";
  }
}

/** Додає дисципліну; якщо додати не можна, повертає той самий об'єкт плану. */
export function addDiscipline(
  plan: BuilderPlan,
  discipline: Discipline,
): BuilderPlan {
  if (!canAdd(plan, discipline).ok) return plan;
  if (discipline.semester_mode === "continuation" && discipline.offerings?.length) {
    if (plan.items.length + discipline.offerings.length > MAX_ITEMS) return plan;
    return {
      ...plan,
      items: [
        ...plan.items,
        ...discipline.offerings.map((offering) => ({
          ...toPlanItem(discipline),
          trimester: offering.trimester,
          credits: offering.credits,
        })),
      ],
    };
  }
  return { ...plan, items: [...plan.items, toPlanItem(discipline)] };
}

export function removeCourse(plan: BuilderPlan, courseId: number): BuilderPlan {
  return { ...plan, items: plan.items.filter((item) => item.course_id !== courseId) };
}

export function replaceWithAlternative(
  plan: BuilderPlan,
  courseId: number,
  alternative: PlanAlternative,
): BuilderPlan {
  const originals = plan.items.filter((item) => item.course_id === courseId);
  const original = originals.find((item) => item.trimester === alternative.trimester);
  if (
    !original ||
    original.trimester !== alternative.trimester ||
    plan.items.some((item) => item.course_id === alternative.course_id)
  )
    return plan;
  const replacements = originals.map((item) =>
    item === original
      ? alternative
      : item.alternatives?.find((option) => option.course_id === alternative.course_id),
  );
  if (replacements.some((item) => !item)) return plan;
  return {
    ...plan,
    items: plan.items.map((item) => {
      const index = originals.indexOf(item);
      if (index < 0) return item;
      const { course_id, title, trimester, credits, is_free_elective, ai_explanation } =
        replacements[index]!;
      return { course_id, title, trimester, credits, is_free_elective, ai_explanation };
    }),
  };
}

export function setLoad(
  plan: BuilderPlan,
  season: "autumn" | "spring" | "summer",
  level: LoadLevel,
): BuilderPlan {
  return { ...plan, load_levels: { ...plan.load_levels, [season]: level } };
}

export function summarize(items: PlanItem[]): {
  total: number;
  free: number;
  byTrimester: Record<Trimester, number>;
} {
  const byTrimester: Record<Trimester, number> = { 1: 0, 2: 0, 3: 0 };
  let total = 0;
  let free = 0;
  for (const item of items) {
    total += item.credits;
    if (item.is_free_elective) free += item.credits;
    byTrimester[item.trimester as Trimester] += item.credits;
  }
  return { total, free, byTrimester };
}

const WHEN: Record<Trimester, string> = { 1: "восени", 2: "навесні", 3: "влітку" };

/** Дисципліна має лише один триместр (збіг з каталогом), тож у чужу колонку її не покласти. */
export function dropVerdict(
  discipline: Discipline,
  column: Trimester,
): { ok: true } | { ok: false; message: string } {
  if (discipline.trimester === column) return { ok: true };
  return {
    ok: false,
    message: `Ця дисципліна викладається ${WHEN[discipline.trimester as Trimester]}`,
  };
}

export function trimesterOf(item: PlanItem): Trimester {
  return item.trimester as Trimester;
}
