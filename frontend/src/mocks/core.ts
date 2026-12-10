// Використання ШІ: Codex оновив демонстраційний прогноз кредитів #288; перевірка: Vitest і typecheck.
// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: core.test.ts і ручний запуск dev з VITE_USE_MOCKS=full.
// Codex уточнив підсумок кредитів і живу валідацію. Перевірка — фронтенд-тести.
// Codex додав демонстраційний цикл генерації. Перевірка: Vitest і Chromium.
// Codex узгодив алфавітний порядок факультетів. Перевірка: Vitest, TypeScript і ESLint.
// Обробники ✅-ендпоінтів, які реальний бекенд уже має. Вмикаються лише в режимі VITE_USE_MOCKS=full,
// щоб увесь застосунок можна було пройти без запущеного бекенду.
import { http, HttpResponse } from "msw";
import type {
  Discipline,
  Instructor,
  PlanGeneration,
  PlanItem,
  PlanResponse,
  Preferences,
} from "../api/types";
import { hasValidDirectionCount } from "../features/preferences/preferences";
import { db } from "./db";
import { configFixture } from "./fixtures";
import { API, apiError, hasAuth, paginate, unauthorized } from "./http";

const DIRECTIONS = [
  "Software Engineering",
  "Data Science",
  "Кібербезпека",
  "Інтелектуальні системи",
];

const INSTRUCTORS: Instructor[] = [
  { id: 1, full_name: "Петренко І. М." },
  { id: 2, full_name: "Коваленко О. В." },
  { id: 3, full_name: "Мельник Т. С." },
  { id: 4, full_name: "Шевченко-Литвиненко Олександра Борисівна" },
];

function discipline(
  id: number,
  title: string,
  instructor: number,
  year: 2 | 3 | 4,
  trimester: 1 | 2 | 3,
  credits: number,
  directions: string[],
): Discipline {
  return {
    id,
    title,
    faculty: directions.length ? "Факультет інформатики" : "Факультет гуманітарних наук",
    description: `Курс «${title}»: лекції, практичні заняття й індивідуальний проєкт.`,
    discipline_type: "elective",
    // Використання ШІ: Codex відокремив демо-категорію від тегів (#289). Перевірка: Vitest.
    credit_category: "professional",
    instructor: INSTRUCTORS[instructor - 1]!.full_name,
    recommended_year: year,
    trimester,
    credits,
    directions,
  };
}

const DISCIPLINES: Discipline[] = [
  discipline(101, "Функціональне програмування", 1, 2, 1, 5, [DIRECTIONS[0]!]),
  discipline(102, "Машинне навчання", 2, 3, 2, 6, [DIRECTIONS[1]!, DIRECTIONS[3]!]),
  discipline(103, "Основи кібербезпеки", 3, 2, 3, 4, [DIRECTIONS[2]!]),
  discipline(104, "Хмарні обчислення та розподілені системи з високим навантаженням", 4, 4, 1, 5, [
    DIRECTIONS[0]!,
  ]),
  discipline(105, "Аналіз даних на Python", 2, 2, 2, 5, [DIRECTIONS[1]!]),
  discipline(106, "Криптографія", 3, 3, 1, 4, [DIRECTIONS[2]!]),
  discipline(107, "Нейронні мережі", 1, 4, 2, 6, [DIRECTIONS[3]!, DIRECTIONS[1]!]),
  discipline(108, "Тестування програмного забезпечення", 1, 2, 3, 3, [DIRECTIONS[0]!]),
  discipline(109, "Візуалізація даних", 2, 3, 3, 3, [DIRECTIONS[1]!]),
  discipline(110, "Безпека веб-застосунків", 3, 3, 2, 5, [DIRECTIONS[2]!, DIRECTIONS[0]!]),
  discipline(111, "Обробка природної мови", 4, 4, 3, 5, [DIRECTIONS[3]!]),
  discipline(112, "Архітектура програмного забезпечення", 1, 3, 1, 5, [DIRECTIONS[0]!]),
  discipline(113, "Бази даних для аналітики", 2, 2, 1, 4, [DIRECTIONS[1]!]),
  discipline(114, "Етичний хакінг", 3, 4, 2, 5, [DIRECTIONS[2]!]),
  discipline(115, "Рекомендаційні системи", 4, 4, 3, 4, [DIRECTIONS[3]!, DIRECTIONS[1]!]),
];

const item = (d: Discipline, free = false): PlanItem => ({
  course_id: d.id,
  title: d.title,
  trimester: d.trimester,
  credits: d.credits,
  is_free_elective: free,
});

function build(
  id: number,
  status: PlanResponse["status"],
  items: PlanItem[],
  year = 2026,
): PlanResponse {
  return {
    id,
    student_id: 42,
    academic_year: year,
    course: 3,
    load_levels: { autumn: "medium", spring: "high", summer: "low" },
    allow_extended_credits: false,
    items,
    status,
    total_credits: items.reduce((sum, i) => sum + i.credits, 0),
    free_elective_credits: items
      .filter((i) => i.is_free_elective)
      .reduce((sum, i) => sum + i.credits, 0),
    created_at: "2026-10-08T10:00:00Z",
  };
}

const seedPlans = (): PlanResponse[] => [
  build(1, "draft", [item(DISCIPLINES[0]!), item(DISCIPLINES[1]!), item(DISCIPLINES[2]!, true)]),
  build(2, "approved", [item(DISCIPLINES[4]!), item(DISCIPLINES[8]!, true)], 2025),
];

// Використання ШІ: Codex узгодив видимість AI-пропозицій у деморежимі (#293). Перевірка — Vitest.
const state = { plans: seedPlans(), nextId: 3, unsavedPlanIds: new Set<number>() };
const generations = new Map<number, { task: PlanGeneration }>();
let nextGenerationId = 1;

export function resetCoreMocks(): void {
  state.plans = seedPlans();
  state.nextId = 3;
  state.unsavedPlanIds.clear();
  generations.clear();
  nextGenerationId = 1;
}

interface PlanBody {
  academic_year: number;
  course: number;
  load_levels: PlanResponse["load_levels"];
  allow_extended_credits?: boolean;
  items: PlanItem[];
}

function validate(body: PlanBody) {
  const credits = db.me.student?.credits;
  const free = body.items.filter((i) => i.is_free_elective).reduce((sum, i) => sum + i.credits, 0);
  const freeAllYears = Math.round(((credits?.free_choice_used ?? 0) + free) * 10) / 10;
  const total = body.items.reduce((sum, i) => sum + i.credits, 0);
  const errors: { code: string; message: string; field: string | null }[] = [];
  if (new Set(body.items.map((i) => i.course_id)).size !== body.items.length) {
    errors.push({
      code: "DUPLICATE_COURSE",
      message: "Дисципліни в плані не повинні повторюватись",
      field: null,
    });
  }
  if (body.items.length > 0 && body.items.every((i) => i.is_free_elective)) {
    errors.push({
      code: "ONLY_FREE_ELECTIVES",
      message: "Не можна обрати лише вільний вибір",
      field: null,
    });
  }
  if (free > 25) {
    errors.push({
      code: "FREE_ELECTIVE_LIMIT_EXCEEDED",
      message: `Перевищено ліміт вільного вибору: ${free} > 25`,
      field: null,
    });
  }
  const doc = db.documents
    .filter((d) => d.academic_year === body.academic_year && d.parse_status === "parsed")
    .at(-1);
  const normative = doc?.normative_courses ?? [];
  const yearTotal =
    total +
    normative
      .filter(
        (n) => !body.items.some((i) => i.course_id === n.course_id && i.trimester === n.trimester),
      )
      .reduce((sum, n) => sum + n.credits, 0);
  const warnings =
    yearTotal >= 57 && Object.values(body.load_levels ?? {}).includes("low")
      ? [
          {
            code: "LOW_LOAD_FUTURE_INCREASE",
            message: "Низьке навантаження цього року збільшить його в наступних",
            field: null,
          },
        ]
      : [];
  const byTrimester: Record<string, number> = { "1": 0, "2": 0, "3": 0 };
  for (const i of body.items) byTrimester[String(i.trimester)]! += i.credits;
  for (const n of normative)
    if (!body.items.some((i) => i.course_id === n.course_id && i.trimester === n.trimester))
      byTrimester[String(n.trimester)]! += n.credits;
  warnings.push({
    code: "WORKLOAD_DATA_INCOMPLETE",
    message: "У демонстраційних дисциплін немає підтверджених годин із САЗ",
    field: null,
  });
  if (yearTotal < 57)
    warnings.push({
      code: "YEAR_CREDITS_BELOW_MIN",
      message: "За рік менше 57 кредитів",
      field: null,
    });
  const workload = Object.fromEntries(
    [1, 2, 3].map((t) => [
      String(t),
      {
        known_weekly_hours: 0,
        complete: false,
        level: null,
        missing_courses: [
          ...body.items
            .filter((i) => i.trimester === t)
            .map((i) => ({ course_id: i.course_id, title: i.title, source: "plan" })),
          ...normative
            .filter((n) => n.trimester === t)
            .map((n) => ({ course_id: n.course_id, title: n.raw_title, source: "deanery" })),
        ],
      },
    ]),
  );
  return {
    valid: false,
    errors,
    warnings,
    summary: {
      total_credits: total,
      free_elective_credits: free,
      free_elective_used_all_years: freeAllYears,
      free_elective_remaining: Math.max(0, Math.round((25 - freeAllYears) * 10) / 10),
      total_credits_used_all_years: Math.round(((credits?.total_used ?? 0) + total) * 10) / 10,
      professional_credits_used_all_years:
        Math.round(((credits?.professional_used ?? 0) + total - free) * 10) / 10,
      year_total_credits: yearTotal,
      credits_by_trimester: byTrimester,
      workload_by_trimester: workload,
      workload_complete: false,
    },
  };
}

const planNotFound = () => apiError(404, "PLAN_NOT_FOUND", "План не знайдено");
const find = (id: unknown) => state.plans.find((p) => p.id === Number(id));
const replace = (plan: PlanResponse) => {
  state.plans = state.plans.map((p) => (p.id === plan.id ? plan : p));
  return plan;
};

export const coreHandlers = [
  http.get(`${API}/config`, () =>
    HttpResponse.json(configFixture({ saz_sync: true, ai_generation: true })),
  ),

  http.post(`${API}/plan-generations`, async ({ request }) => {
    if (!hasAuth(request)) return unauthorized();
    if ([...generations.values()].some(({ task }) => task.status === "pending")) {
      return apiError(409, "GENERATION_IN_PROGRESS", "Генерація вже триває");
    }
    const preferences = (await request.json()) as Preferences;
    if (!hasValidDirectionCount(preferences.direction_ids ?? [])) {
      return apiError(422, "VALIDATION_ERROR", "Невалідні вхідні дані", [
        { field: "direction_ids", message: "Оберіть від одного до трьох напрямків" },
      ]);
    }
    if (preferences.direction_ids.some((id) => !db.admin.directions.some((direction) => direction.id === id))) {
      return apiError(422, "VALIDATION_ERROR", "Невалідні вхідні дані", [
        { field: "direction_ids", message: "DIRECTION_NOT_FOUND: напрямок не існує" },
      ]);
    }
    const task: PlanGeneration = {
      id: nextGenerationId++,
      status: "pending",
      plan_id: null,
      notices: [],
    };
    const generation = { task };
    generations.set(task.id, generation);
    setTimeout(() => {
      if (generations.get(task.id) !== generation) return;
      const draft = build(
        state.nextId++,
        "draft",
        [
          item(DISCIPLINES[0]!),
          {
            ...item(DISCIPLINES[1]!),
            ai_explanation: "Доповнює напрям Data Science практикою оцінювання моделей.",
            alternatives: [{ ...item(DISCIPLINES[4]!), rank: 1 }],
          },
          item(DISCIPLINES[2]!, true),
        ],
        preferences.academic_year,
      );
      draft.course = db.me.student?.course_year ?? draft.course;
      const levels = preferences.load_levels;
      draft.load_levels = {
        autumn: levels.autumn ?? "medium",
        spring: levels.spring ?? "medium",
        summer: levels.summer ?? "medium",
      };
      state.plans.push(draft);
      state.unsavedPlanIds.add(draft.id);
      generation.task = {
        ...generation.task,
        status: "succeeded",
        plan_id: draft.id,
        notices: [
          {
            code: "YEAR_CREDITS_BELOW_MIN",
            course_id: null,
            message: "Перевірте річну суму кредитів з урахуванням нормативних дисциплін.",
          },
        ],
      };
    }, 1800);
    return HttpResponse.json(task, { status: 202 });
  }),

  http.get(`${API}/plan-generations/:id`, ({ request, params }) => {
    if (!hasAuth(request)) return unauthorized();
    const generation = generations.get(Number(params.id));
    if (!generation) return apiError(404, "GENERATION_NOT_FOUND", "Генерацію не знайдено");
    return HttpResponse.json(generation.task);
  }),

  // Довідник напрямків спільний з адмінкою, тож додані там напрямки одразу видно скрізь.
  http.get(`${API}/directions`, () => HttpResponse.json({ directions: db.admin.directions })),

  http.get(`${API}/specialties`, ({ request }) => {
    if (!hasAuth(request)) return unauthorized();
    return HttpResponse.json({
      specialties: ["Інженерія програмного забезпечення", "Комп'ютерні науки", "Прикладна математика"],
    });
  }),

  http.get(`${API}/instructors`, ({ request }) => {
    const url = new URL(request.url);
    const q = (url.searchParams.get("q") ?? "").toLowerCase();
    const found = INSTRUCTORS.filter((i) => i.full_name.toLowerCase().includes(q));
    const { page, pagination } = paginate(found, url);
    return HttpResponse.json({ instructors: page, pagination });
  }),

  http.get(`${API}/disciplines/faculties`, ({ request }) => {
    if (!hasAuth(request)) return unauthorized();
    const names = DISCIPLINES.map((course) => course.faculty).filter((faculty): faculty is string => !!faculty);
    const faculties = [...new Set(names)].sort((a, b) => a.localeCompare(b, "uk"));
    return HttpResponse.json({ faculties });
  }),

  http.get(`${API}/disciplines`, ({ request }) => {
    if (!hasAuth(request)) return unauthorized();
    const url = new URL(request.url);
    const get = (key: string) => url.searchParams.get(key);
    const found = DISCIPLINES.filter(
      (d) =>
        (!get("faculty") || d.faculty === get("faculty")) &&
        (!get("q") || d.title.toLocaleLowerCase().includes(get("q")!.toLocaleLowerCase().trim())) &&
        (!get("direction") || d.directions?.includes(get("direction")!)) &&
        (!get("trimester") || d.trimester === Number(get("trimester"))) &&
        (!get("recommended_year") || d.recommended_year === Number(get("recommended_year"))) &&
        (!get("instructor") ||
          d.instructor.toLowerCase().includes(get("instructor")!.toLowerCase())) &&
        (!get("min_credits") || d.credits >= Number(get("min_credits"))) &&
        (!get("max_credits") || d.credits <= Number(get("max_credits"))),
    );
    const { page, pagination } = paginate(found, url, 20);
    return HttpResponse.json({ disciplines: page, pagination });
  }),

  http.get(`${API}/plans`, ({ request }) => {
    if (!hasAuth(request)) return unauthorized();
    const url = new URL(request.url);
    const status = url.searchParams.get("status");
    const { page, pagination } = paginate(
      state.plans.filter((p) => !state.unsavedPlanIds.has(p.id) && (!status || p.status === status)),
      url,
      100,
    );
    return HttpResponse.json({ plans: page, pagination });
  }),

  http.post(`${API}/plans/validate`, async ({ request }) =>
    HttpResponse.json(validate((await request.json()) as PlanBody)),
  ),

  http.post(`${API}/plans`, async ({ request }) => {
    const body = (await request.json()) as PlanBody;
    const plan = {
      ...build(state.nextId++, "draft", body.items, body.academic_year),
      course: body.course,
      ...(body.load_levels ? { load_levels: body.load_levels } : {}), // 4 курс: рівні рахує сервер
      allow_extended_credits: body.course === 4 && body.allow_extended_credits === true,
    };
    state.plans = [...state.plans, plan];
    return HttpResponse.json(plan, { status: 201 });
  }),

  http.get(`${API}/plans/:id`, ({ params }) => {
    const plan = find(params.id);
    return plan ? HttpResponse.json(plan) : planNotFound();
  }),

  http.put(`${API}/plans/:id`, async ({ params, request }) => {
    const existing = find(params.id);
    if (!existing) return planNotFound();
    if (existing.status !== "draft")
      return apiError(409, "PLAN_NOT_EDITABLE", "Редагувати можна лише чернетку");
    const body = (await request.json()) as PlanBody;
    if (new URL(request.url).searchParams.get("save_draft") !== "false") {
      state.unsavedPlanIds.delete(existing.id);
    }
    return HttpResponse.json(
      replace({
        ...build(existing.id, "draft", body.items, body.academic_year),
        course: body.course,
        ...(body.load_levels ? { load_levels: body.load_levels } : {}),
        allow_extended_credits: body.course === 4 && body.allow_extended_credits === true,
      }),
    );
  }),

  http.delete(`${API}/plans/:id`, ({ params }) => {
    const existing = find(params.id);
    if (!existing) return planNotFound();
    if (existing.status !== "draft")
      return apiError(409, "PLAN_NOT_EDITABLE", "Видалити можна лише чернетку");
    state.plans = state.plans.filter((p) => p.id !== existing.id);
    state.unsavedPlanIds.delete(existing.id);
    return new HttpResponse(null, { status: 204 });
  }),

  // Використання ШІ: Codex додав mock повернення збереженого плану (#356). Перевірка: Vitest.
  http.post(`${API}/plans/:id/withdraw`, ({ params }) => {
    const existing = find(params.id);
    if (!existing) return planNotFound();
    if (existing.status !== "submitted")
      return apiError(409, "PLAN_NOT_WITHDRAWABLE", "Повернути в чернетку можна лише актуальний план");
    state.unsavedPlanIds.delete(existing.id);
    return HttpResponse.json(replace({ ...existing, status: "draft" }));
  }),

  http.post(`${API}/plans/:id/submit`, ({ params }) => {
    const existing = find(params.id);
    if (!existing) return planNotFound();
    if (existing.status !== "draft")
      return apiError(409, "PLAN_NOT_SUBMITTABLE", "Зробити актуальною можна лише чернетку");
    if (
      state.plans.some(
        (plan) =>
          plan.student_id === existing.student_id &&
          plan.academic_year === existing.academic_year &&
          plan.status !== "draft",
      )
    ) {
      return apiError(409, "ACTIVE_PLAN_ALREADY_EXISTS", "На цей навчальний рік уже є актуальний план");
    }
    state.unsavedPlanIds.delete(existing.id);
    return HttpResponse.json(replace({ ...existing, status: "submitted" }));
  }),
];
// Використання ШІ: Codex узгодив моки з неповними годинами #291; перевірка: Vitest і typecheck.
// Використання ШІ: Codex узгодив mock подання з правилом одного активного плану; перевірка: Vitest.
