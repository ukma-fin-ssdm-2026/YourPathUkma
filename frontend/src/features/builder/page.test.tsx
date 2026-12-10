// Використання ШІ: Codex узгодив тестові запити з FR-007 (#289). Перевірка: автоматизовані тести.
// Використання ШІ: Codex оновив перевірки студентського сценарію #293. Перевірка — Vitest.
// Використання ШІ: Codex перевірив збереження заміни через API; перевірка: Vitest.
// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: npm test (тести спершу впали).
// Codex додав регресії генерації й заміни. Перевірка: Vitest.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { RouterProvider, createMemoryRouter } from "react-router";
import type { DeaneryDocument, PlanItem } from "../../api/types";
import { useSession } from "../../auth/session";
import { db } from "../../mocks/db";
import { authResponse, configFixture, normativeCourses } from "../../mocks/fixtures";
import { server } from "../../mocks/server";
import {
  configHandler,
  directionsHandler,
  disciplineFixture,
  disciplinesHandler,
  planFixture,
  plansCrudHandlers,
  validateHandler,
} from "../../test/handlers";
import { defaultPreferences } from "../preferences/preferences";
import { BuilderPage } from "./BuilderPage";

const MACHINE = disciplineFixture({
  id: 5,
  title: "Машинне навчання",
  trimester: 2,
  credits: 6,
  directions: ["Data Science"],
});
const FP = disciplineFixture({
  id: 101,
  title: "Функціональне програмування",
  trimester: 1,
  credits: 5,
});

function renderPage(entry = "/path/create?year=2026") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(
    [
      { path: "/path/create", element: <BuilderPage /> },
      { path: "/path/create/preferences", element: <p>Форма побажань</p> },
      { path: "/", element: <p>профіль</p> },
      { path: "/path/saved", element: <p>збережені</p> },
    ],
    { initialEntries: [entry] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

function asStudent(course: 1 | 2 | 3 | 4) {
  const student = db.me.student!;
  db.me = {
    ...db.me,
    student: {
      ...student,
      course_year: course,
      onboarding_required: false,
      can_create_plan: course >= 2,
      load_levels_mode: course === 4 ? "auto" : "manual",
    },
  };
}

const column = (name: string) => screen.getByRole("region", { name });
const item = (id: number, trimester: 1 | 2 | 3, title = `Дисципліна ${id}`): PlanItem => ({
  course_id: id,
  title,
  trimester,
  credits: 5,
  is_free_elective: false,
});
const parsedDoc = (): DeaneryDocument => ({
  id: 1,
  academic_year: 2026,
  original_filename: "plan.pdf",
  mime_type: "pdf",
  size_bytes: 1000,
  parse_status: "parsed",
  parse_error: null,
  uploaded_at: "2026-10-08T10:00:00Z",
  normative_courses: normativeCourses(),
});

// Використання ШІ: Codex перевірив позначку «Вже пройдено» для архівного PDF через Vitest.
it("позначає дисципліну з PDF попереднього року як пройдену", async () => {
  asStudent(3);
  server.use(
    disciplinesHandler([FP]),
    http.get("*/api/v1/me/academic-history", () => HttpResponse.json({ years: [{
      academic_year: 2024, course_year: 1, total_credits: 5,
      records: [{ course_id: FP.id, academic_year: 2024, trimester: 1, source: "deanery_document", verified: false }],
    }] })),
  );
  renderPage();
  expect(await screen.findByText("Вже пройдено")).toBeInTheDocument();
});

beforeEach(() => {
  useSession.getState().setAuthenticated(authResponse());
  asStudent(3);
  server.use(
    configHandler(),
    directionsHandler(["Data Science", "Cybersecurity"]),
    disciplinesHandler([FP, MACHINE]),
    validateHandler(),
  );
});

const generateLabel = "Згенерувати план з ШІ";
const generationUrl = "*/api/v1/plan-generations";
const pending = { id: 42, status: "pending", plan_id: null, notices: [] };

function enableAi() {
  server.use(configHandler({ features: configFixture({ ai_generation: true }).features }));
}

describe("Генерація плану з ШІ", () => {
  it("при вимкненій функції не показує дію", async () => {
    renderPage();
    await screen.findByRole("heading", { name: /План на/ });
    expect(screen.queryByRole("button", { name: generateLabel })).not.toBeInTheDocument();
  });

  it.each([false, true])("відкриває побажання без напрямків (старий запис: %s)", async (legacy) => {
    enableAi();
    if (legacy) db.preferences[2026] = { ...defaultPreferences(2026), updated_at: "2026-10-08T10:00:00Z" };
    else delete db.preferences[2026];
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: generateLabel }));
    expect(await screen.findByText("Форма побажань")).toBeInTheDocument();
  });

  it("опитує задачу, захищає незбережені зміни і замінює дисципліну", async () => {
    enableAi();
    const preferences = { ...defaultPreferences(2026), direction_ids: [1], updated_at: "2026-10-08T10:00:00Z" };
    db.preferences[2026] = preferences;
    let posted: unknown;
    const crud = plansCrudHandlers([
      planFixture({ id: 88, items: [{
        ...item(5, 2, "Машинне навчання"), ai_explanation: "Відповідає напряму.",
        alternatives: [{ ...item(19, 2, "Аналіз даних на Python"), rank: 1 }],
      } as PlanItem] }),
    ]);
    server.use(
      http.post(generationUrl, async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json(pending, { status: 202 });
      }),
      http.get(`${generationUrl}/42`, () =>
        HttpResponse.json({
          ...pending,
          status: "succeeded",
          plan_id: 88,
          notices: [{ code: "TEST", course_id: null, message: "Перевірте річне навантаження." }],
        }),
      ),
      ...crud.handlers,
    );
    const router = renderPage();
    await userEvent.click(await screen.findByRole("button", { name: generateLabel }));
    expect(await screen.findByText("Генеруємо план…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: generateLabel })).toBeDisabled();
    await userEvent.click(
      await screen.findByRole("button", { name: "Додати Функціональне програмування" }),
    );
    expect(posted).toMatchObject({ academic_year: 2026, direction_ids: [1] });
    expect(posted).not.toHaveProperty("updated_at");
    await userEvent.click(
      await screen.findByRole("button", { name: "Відкрити чернетку" }, { timeout: 4500 }),
    );
    expect(screen.getByText("Перевірте річне навантаження.")).toBeInTheDocument();
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Відкрити чернетку" }));
    expect(router.state.location.search).toContain("plan=88");
    await userEvent.click(await screen.findByText("Альтернативи"));
    await userEvent.click(
      screen.getByRole("button", { name: "Замінити на Аналіз даних на Python" }),
    );
    await waitFor(() => expect(crud.calls.put).toBe(1));
    expect(within(column("Весна")).getByText("Аналіз даних на Python")).toBeVisible();
    expect(within(column("Весна")).queryByText("Машинне навчання")).not.toBeInTheDocument();
  }, 10_000);

  it.each([
    [409, "Генерація вже триває. Спробуйте пізніше."],
    [429, "Забагато запитів. Спробуйте пізніше."],
    [500, "Не вдалося запустити генерацію. Спробуйте ще раз."],
  ])("показує помилку запуску %s", async (status, message) => {
    enableAi();
    db.preferences[2026] = { ...defaultPreferences(2026), direction_ids: [1], updated_at: "2026-10-08T10:00:00Z" };
    const post = vi.fn(() => new HttpResponse(null, { status }));
    server.use(http.post(generationUrl, post));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: generateLabel }));
    expect(await screen.findByText(message)).toBeVisible();
    expect(post).toHaveBeenCalledTimes(1);
  });

  it("повторює перевірку тієї самої задачі й зупиняє опитування після виходу", async () => {
    enableAi();
    db.preferences[2026] = { ...defaultPreferences(2026), direction_ids: [1], updated_at: "2026-10-08T10:00:00Z" };
    const post = vi.fn(() => HttpResponse.json(pending, { status: 202 }));
    const status = vi
      .fn()
      .mockReturnValueOnce(new HttpResponse(null, { status: 503 }))
      .mockImplementation(() => HttpResponse.json(pending));
    server.use(http.post(generationUrl, post), http.get(`${generationUrl}/42`, status));
    const router = renderPage();
    await userEvent.click(await screen.findByRole("button", { name: generateLabel }));
    const retry = await screen.findByRole("button", { name: "Перевірити стан" }, { timeout: 4500 });
    await userEvent.click(retry);
    await waitFor(() => expect(status).toHaveBeenCalledTimes(2));
    expect(post).toHaveBeenCalledTimes(1);
    await router.navigate("/path/saved");
    await screen.findByText("збережені");
    await new Promise((resolve) => setTimeout(resolve, 3200));
    expect(status).toHaveBeenCalledTimes(2);
  }, 12_000);
});

describe("BuilderPage: початковий стан", () => {
  it("новий план: три порожні колонки, нулі, а перевірка не надсилається", async () => {
    let validateCalls = 0;
    server.use(validateHandler(() => (validateCalls += 1)));
    renderPage();
    for (const name of ["Осінь", "Весна", "Літо"]) {
      expect(await screen.findByRole("region", { name })).toBeInTheDocument();
    }
    expect(screen.getByText("із 57–60").parentElement).toHaveTextContent("0 із 57–60");
    await new Promise((resolve) => setTimeout(resolve, 600));
    expect(validateCalls).toBe(0);
  });

  it("збій завантаження побажань дає повідомлення, а не вічне «Завантаження…»", async () => {
    server.use(
      http.get("*/api/v1/preferences/:year", () =>
        HttpResponse.json({ code: "INTERNAL_ERROR", message: "x", details: [] }, { status: 500 }),
      ),
    );
    renderPage();
    expect(await screen.findByText(/Не вдалося завантажити побажання/)).toBeInTheDocument();
  });

  it("?plan=1 підвантажує елементи у відповідні колонки", async () => {
    const crud = plansCrudHandlers([
      planFixture({
        id: 1,
        items: [item(1, 1, "Функціональне програмування"), item(2, 2, "Мова Haskell")],
      }),
    ]);
    server.use(...crud.handlers);
    renderPage("/path/create?year=2026&plan=1");
    expect(
      await within(await screen.findByRole("region", { name: "Осінь" })).findByText(
        "Функціональне програмування",
      ),
    ).toBeInTheDocument();
    expect(within(column("Весна")).getByText("Мова Haskell")).toBeInTheDocument();
  });

  it("початкове навантаження береться з побажань", async () => {
    db.preferences[2026] = {
      ...defaultPreferences(2026),
      load_levels: { autumn: "medium", spring: "medium", summer: "low" },
    };
    renderPage();
    const summer = await screen.findByRole("group", { name: "Навантаження: літо" });
    await waitFor(() =>
      expect(within(summer).getByRole("button", { name: "Низьке" })).toHaveAttribute(
        "aria-pressed",
        "true",
      ),
    );
  });

  it("для 4 курсу навантаження заблоковано", async () => {
    asStudent(4);
    renderPage();
    const autumn = await screen.findByRole("group", { name: "Навантаження: осінь" });
    await waitFor(() => {
      for (const button of within(autumn).getAllByRole("button")) expect(button).toBeDisabled();
    });
  });

  it("лише на 4 курсі є перемикач «Деканат дозволив до 62,5 кр.»", async () => {
    renderPage();
    await screen.findByRole("heading", { name: /План на/ });
    expect(screen.queryByRole("switch", { name: "Деканат дозволив до 62,5 кр." })).not.toBeInTheDocument();
  });

  it("перемикач 4 курсу потрапляє в тіло плану, а за замовчуванням вимкнений і не надсилається", async () => {
    asStudent(4);
    const crud = plansCrudHandlers();
    server.use(...crud.handlers);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Додати Машинне навчання" }));
    const extended = screen.getByRole("switch", { name: "Деканат дозволив до 62,5 кр." });
    expect(extended).toHaveAttribute("aria-checked", "false");
    await userEvent.click(screen.getByRole("button", { name: "Зберегти чернетку" }));
    await waitFor(() => expect(crud.calls.post).toBe(1));
    expect(crud.bodies[0]).not.toHaveProperty("allow_extended_credits");

    await userEvent.click(screen.getByRole("switch", { name: "Деканат дозволив до 62,5 кр." }));
    expect(screen.getByRole("switch", { name: "Деканат дозволив до 62,5 кр." })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await userEvent.click(screen.getByRole("button", { name: "Зберегти чернетку" }));
    await waitFor(() => expect(crud.calls.put).toBe(1));
    expect(crud.bodies[1]).toMatchObject({ course: 4, allow_extended_credits: true });
  });

  it("збережений прапорець 4 курсу відновлюється при відкритті чернетки", async () => {
    asStudent(4);
    server.use(
      ...plansCrudHandlers([
        planFixture({ id: 7, course: 4, academic_year: 2026, allow_extended_credits: true, items: [item(5, 2)] }),
      ]).handlers,
    );
    renderPage("/path/create?year=2026&plan=7");
    expect(await screen.findByRole("switch", { name: "Деканат дозволив до 62,5 кр." })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });

  it("не додає дисципліну, що перевищить обраний рівень навантаження, і вимикає замалі рівні", async () => {
    const hungry = disciplineFixture({
      id: 777,
      title: "Важка дисципліна",
      trimester: 1,
      credits: 5,
      offerings: [{ trimester: 1, credits: 5, weekly_hours: 2 }],
    });
    server.use(
      disciplinesHandler([hungry, MACHINE]),
      http.post("*/api/v1/plans/validate", () =>
        HttpResponse.json({
          valid: true,
          errors: [],
          warnings: [],
          summary: {
            workload_complete: true,
            workload_by_trimester: {
              "1": { known_weekly_hours: 22, complete: true, missing_courses: [], level: "medium" },
            },
          },
        }),
      ),
    );
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Додати Машинне навчання" }));
    const autumn = await screen.findByRole("group", { name: "Навантаження: осінь" });
    // 22 год на тиждень уже відомі: «низьке» (< 20) недоступне, «середнє» (< 23) ще можливе
    await waitFor(() => expect(within(autumn).getByRole("button", { name: "Низьке" })).toBeDisabled());
    expect(within(autumn).getByRole("button", { name: "Середнє" })).toBeEnabled();

    await userEvent.click(screen.getByRole("button", { name: "Додати Важка дисципліна" }));
    expect(await screen.findByText(/Дисципліна перевищить обране навантаження \(середнє, менше 23 год/)).toBeInTheDocument();
    expect(within(column("Осінь")).queryByText("Важка дисципліна")).not.toBeInTheDocument();
  });

  it("для 1 курсу замість конструктора пояснення й посилання на профіль", async () => {
    asStudent(1);
    renderPage();
    expect(await screen.findByText(/Для 1 курсу план формує деканат/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "До профілю" })).toHaveAttribute("href", "/");
    expect(screen.queryByRole("region", { name: "Осінь" })).not.toBeInTheDocument();
  });
});

describe("BuilderPage: додавання", () => {
  it("«+» кладе дисципліну в колонку її триместру", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Додати Машинне навчання" }));
    expect(within(column("Весна")).getByText("Машинне навчання")).toBeInTheDocument();
    expect(within(column("Осінь")).queryByText("Машинне навчання")).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Додати Машинне навчання" })).toBeDisabled();
  });

  it("тег залежить від напрямків із побажань", async () => {
    db.preferences[2026] = { ...defaultPreferences(2026), direction_ids: [1] };
    renderPage();
    const row = (await screen.findByText("Машинне навчання")).closest("div")!.parentElement!;
    await waitFor(() => expect(within(row).getByText("профорієнтовна")).toBeInTheDocument());
  });

  it("31-ша дисципліна не додається, причина показана", async () => {
    const thirty = Array.from({ length: 30 }, (_, i) => item(i + 1000, 1));
    server.use(...plansCrudHandlers([planFixture({ id: 1, items: thirty })]).handlers);
    renderPage("/path/create?year=2026&plan=1");
    await userEvent.click(await screen.findByRole("button", { name: "Додати Машинне навчання" }));
    expect(await screen.findByText("У плані може бути не більше 30 дисциплін")).toBeInTheDocument();
    expect(within(column("Весна")).queryByText("Машинне навчання")).not.toBeInTheDocument();
  });

  it("видалення з колонки прибирає дисципліну й знову відкриває «+»", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Додати Машинне навчання" }));
    await userEvent.click(screen.getByRole("button", { name: "Прибрати Машинне навчання" }));
    expect(within(column("Весна")).queryByText("Машинне навчання")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Додати Машинне навчання" })).toBeEnabled();
  });
});

describe("BuilderPage: документ деканату", () => {
  it("нормативні показуються в колонках і входять у кредити за рік", async () => {
    db.documents.push(parsedDoc());
    renderPage();
    expect(
      await within(await screen.findByRole("region", { name: "Осінь" })).findByText(
        "Архітектура ПЗ",
      ),
    ).toBeInTheDocument();
    expect(within(column("Осінь")).getByText("від деканату")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByText("із 57–60").parentElement).toHaveTextContent("29 із 57–60"),
    );
  });

  it("дисципліна, яку вже додав деканат, у каталозі недоступна", async () => {
    db.documents.push(parsedDoc());
    server.use(
      disciplinesHandler([disciplineFixture({ id: 301, title: "Архітектура ПЗ", trimester: 1 })]),
    );
    renderPage();
    const button = await screen.findByRole("button", { name: "Додати Архітектура ПЗ" });
    await waitFor(() => expect(button).toBeDisabled());
    expect(screen.getAllByText("Додав деканат").length).toBeGreaterThan(0);
  });
});

describe("BuilderPage: недоступний план", () => {
  it("відсутній план: «План не знайдено»", async () => {
    server.use(...plansCrudHandlers([]).handlers);
    renderPage("/path/create?year=2026&plan=99");
    expect(await screen.findByText("План не знайдено")).toBeInTheDocument();
  });

  it("поданий план не можна редагувати", async () => {
    server.use(...plansCrudHandlers([planFixture({ id: 3, status: "submitted" })]).handlers);
    renderPage("/path/create?year=2026&plan=3");
    expect(
      await screen.findByText("Редагувати можна лише чернетку"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Збережені плани" })).toHaveAttribute(
      "href",
      "/path/saved",
    );
    expect(screen.queryByRole("region", { name: "Осінь" })).not.toBeInTheDocument();
  });
});

// Використання ШІ: регресії збоїв допоміжних даних #220; Vitest red/green.
it.each(["me/academic-history", "deanery-documents"])(
  "blocks builder on failed %s and recovers",
  async (path) => {
    db.preferences[2026] = { ...defaultPreferences(2026), direction_ids: [1], updated_at: "2026-10-08T10:00:00Z" };
    server.use(http.get(`*/api/v1/${path}`, () => new HttpResponse(null, { status: 503 })));
    renderPage();
    expect(
      await screen.findByText("Не вдалося завантажити дані для перевірки плану"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Зберегти чернетку" })).not.toBeInTheDocument();
    server.use(
      http.get(`*/api/v1/${path}`, () =>
        HttpResponse.json(path.startsWith("me/") ? { years: [] } : { deanery_documents: [] }),
      ),
    );
    await userEvent.click(screen.getByRole("button", { name: "Повторити" }));
    expect(await screen.findByRole("button", { name: "Зберегти чернетку" })).toBeInTheDocument();
  },
);

// Використання ШІ: Codex перевірив відхилену сервером заміну; перевірка: Vitest.
it("зберігає початкову дисципліну, якщо сервер відхиляє заміну", async () => {
  const crud = plansCrudHandlers([planFixture({
    id: 88,
    items: [{ ...item(5, 2, "Машинне навчання"),
      alternatives: [{ ...item(19, 2, "Аналіз даних на Python"), rank: 1 }],
    } as PlanItem],
  })]);
  server.use(...crud.handlers);
  server.use(http.put("*/api/v1/plans/88", () => HttpResponse.json(
    { code: "VALIDATION_ERROR", message: "Каталог змінився" }, { status: 422 },
  )));
  renderPage("/path/create?year=2026&plan=88");
  await userEvent.click(await screen.findByText("Альтернативи"));
  await userEvent.click(screen.getByRole("button", { name: "Замінити на Аналіз даних на Python" }));
  expect(await screen.findByText("Не вдалося застосувати заміну. Перевірте актуальність дисципліни.")).toBeVisible();
  expect(within(column("Весна")).getByText("Машинне навчання")).toBeVisible();
});
