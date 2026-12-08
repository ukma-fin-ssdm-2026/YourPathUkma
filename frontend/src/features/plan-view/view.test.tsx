// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: npm test (тести спершу впали).
// Codex уточнив конфігурацію відгуків. Перевірка — фронтенд-тести.
// Codex узгодив дії з доступністю конструктора. Перевірка — фронтенд-тести.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse, delay } from "msw";
import type { ReactNode } from "react";
import { RouterProvider, createMemoryRouter } from "react-router";
import type { PlanItem } from "../../api/types";
import { useSession } from "../../auth/session";
import { db } from "../../mocks/db";
import { authResponse } from "../../mocks/fixtures";
import { server } from "../../mocks/server";
import { mockDownloads } from "../../test/downloads";
import { configFixture, configHandler, planFixture, plansCrudHandlers } from "../../test/handlers";
import { LimitsStrip } from "../profile/LimitsStrip";
import { useMe } from "../profile/useMe";
import { PlanViewPage } from "./PlanViewPage";

const item = (
  id: number,
  trimester: 1 | 2 | 3,
  credits: number,
  free = false,
  title = `Дисципліна ${id}`,
): PlanItem => ({
  course_id: id,
  title,
  trimester,
  credits,
  is_free_elective: free,
});

const plan = (overrides = {}) =>
  planFixture({
    id: 1,
    academic_year: 2026,
    course: 3,
    status: "draft",
    items: [
      item(1, 1, 5, false, "Функціональне програмування"),
      item(2, 2, 3, true, "Управління продуктом"),
    ],
    total_credits: 8,
    free_elective_credits: 3,
    load_levels: { autumn: "medium", spring: "high", summer: "low" },
    ...overrides,
  });

function ProfileCredits() {
  const credits = useMe().data?.student?.credits;
  return credits ? <LimitsStrip credits={credits} /> : null;
}

function renderPage(path = "/path/plan/1", extra?: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createMemoryRouter(
    [
      { path: "/path/plan/:id", element: <PlanViewPage /> },
      { path: "/path/plan", element: <p>список планів</p> },
      { path: "/path/create", element: <p>конструктор</p> },
    ],
    { initialEntries: [path] },
  );
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
      {extra}
    </QueryClientProvider>,
  );
  return router;
}

const saved = mockDownloads();

beforeEach(() => {
  useSession.getState().setAuthenticated(authResponse());
  db.me.student = { ...db.me.student!, course_year: 3, can_create_plan: true };
  server.use(configHandler(), ...plansCrudHandlers([plan()]).handlers);
});

describe("PlanViewPage: вміст", () => {
  it("показує заголовок, статус, метрики й дисципліни по триместрах", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { name: /План на 2026\/2027/ })).toBeInTheDocument();
    expect(screen.getByText("Чернетка")).toBeInTheDocument();
    expect(screen.getByText("Чернетка: ще можна редагувати")).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Осінь" })).getByText(
        "Функціональне програмування",
      ),
    ).toBeInTheDocument();
    const spring = screen.getByRole("region", { name: "Весна" });
    expect(within(spring).getByText("Управління продуктом")).toBeInTheDocument();
    expect(within(spring).getByText("вільний вибір")).toBeInTheDocument();
    // Використання ШІ: Codex перевірив відображення збереженої категорії (#289). Перевірка: Vitest.
    expect(within(screen.getByRole("region", { name: "Осінь" })).getByText("профорієнтовна")).toBeInTheDocument();
    expect(within(spring).getByText("Навантаження: високе")).toBeInTheDocument();
    expect(
      within(screen.getByRole("region", { name: "Осінь" })).getByText("Навантаження: середнє"),
    ).toBeInTheDocument();
  });

  it("порожній триместр каже, що дисциплін немає", async () => {
    renderPage();
    const summer = await screen.findByRole("region", { name: "Літо" });
    expect(within(summer).getByText("Дисциплін немає")).toBeInTheDocument();
    expect(within(summer).getByText("Навантаження: низьке")).toBeInTheDocument();
  });

  it("довга назва без пробілів переноситься", async () => {
    const longTitle = "Д".repeat(300);
    server.use(...plansCrudHandlers([plan({ items: [item(1, 1, 5, false, longTitle)] })]).handlers);
    renderPage();
    expect(await screen.findByText(longTitle)).toHaveClass("break-words");
  });

  it("лише чернетку можна редагувати", async () => {
    renderPage();
    expect(await screen.findByRole("link", { name: "Редагувати" })).toHaveAttribute(
      "href",
      "/path/create?plan=1",
    );
  });

  it("затверджений план без кнопки «Редагувати» і з відповідним підписом", async () => {
    server.use(...plansCrudHandlers([plan({ status: "approved" })]).handlers);
    renderPage();
    expect(await screen.findByText("Затверджено деканатом")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Редагувати" })).not.toBeInTheDocument();
  });

  // Використання ШІ: Codex додав перевірку підтвердження та оновлення статусу (#356). Перевірка: Vitest.
  it("повертає актуальний план у чернетку після підтвердження", async () => {
    const submitted = plan({ status: "submitted" });
    let calls = 0;
    let totalUsed = 20;
    server.use(
      ...plansCrudHandlers([submitted]).handlers,
      http.get("*/api/v1/me", () => {
        const student = db.me.student!;
        return HttpResponse.json({
          ...db.me,
          student: { ...student, credits: { ...student.credits, total_used: totalUsed } },
        });
      }),
      http.post("*/api/v1/plans/1/withdraw", () => {
        calls += 1;
        totalUsed = 12;
        return HttpResponse.json({ ...submitted, status: "draft" });
      }),
    );
    renderPage("/path/plan/1", <ProfileCredits />);
    expect(await screen.findByRole("progressbar", { name: "Усього" })).toHaveAttribute("aria-valuenow", "20");
    const withdraw = await screen.findByRole("button", { name: "Повернути в чернетку" });
    await userEvent.click(withdraw);
    const dialog = await screen.findByRole("dialog", { name: "Повернути план у чернетку?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Скасувати" }));
    expect(calls).toBe(0);
    expect(screen.getByRole("progressbar", { name: "Усього" })).toHaveAttribute("aria-valuenow", "20");

    await userEvent.click(withdraw);
    await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Повернути в чернетку" }));
    expect(await screen.findByRole("link", { name: "Редагувати" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Експорт PDF" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Повернути в чернетку" })).not.toBeInTheDocument();
    expect(calls).toBe(1);
    await waitFor(() =>
      expect(screen.getByRole("progressbar", { name: "Усього" })).toHaveAttribute("aria-valuenow", "12"),
    );
  });

  it("посилання на відгуки безпечне, а «До списку планів» веде назад", async () => {
    const url = "https://reviews.ukma.edu.ua/reviews";
    server.use(configHandler({ reviews_url: url }));
    renderPage();
    const reviews = await screen.findByRole("link", { name: /Почитати відгуки/ });
    expect(reviews).toHaveAttribute("href", url);
    expect(reviews).toHaveAttribute("target", "_blank");
    expect(reviews).toHaveAttribute("rel", "noopener noreferrer");
    await userEvent.click(screen.getByRole("link", { name: "До списку планів" }));
    expect(await screen.findByText("список планів")).toBeInTheDocument();
  });

  it("приховує відгуки, якщо посилання не налаштовано", async () => {
    renderPage();
    await screen.findByRole("heading", { name: /План на 2026\/2027/ });
    expect(screen.queryByRole("link", { name: /Почитати відгуки/ })).not.toBeInTheDocument();
  });
});

describe("PlanViewPage: недоступний план", () => {
  it.each([
    ["відсутній", "/path/plan/99"],
    ["некоректний id", "/path/plan/abc"],
  ])("%s показує «План не знайдено» з посиланням на список", async (_name, path) => {
    renderPage(path);
    expect(await screen.findByText("План не знайдено")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Індивідуальні плани" })).toHaveAttribute(
      "href",
      "/path/plan",
    );
  });

  it("чужий план (403) показується так само", async () => {
    server.use(
      http.get("*/api/v1/plans/:id", () =>
        HttpResponse.json({ code: "PLAN_FORBIDDEN", message: "x", details: [] }, { status: 403 }),
      ),
    );
    renderPage();
    expect(await screen.findByText("План не знайдено")).toBeInTheDocument();
  });
});

describe("PlanViewPage: експорт PDF", () => {
  beforeEach(() => {
    server.use(...plansCrudHandlers([plan({ status: "submitted" })]).handlers);
  });

  it("для чернетки кнопки експорту немає", async () => {
    server.use(...plansCrudHandlers([plan({ status: "draft" })]).handlers);
    renderPage();
    await screen.findByRole("heading", { name: /План на 2026\/2027/ });
    expect(screen.queryByRole("button", { name: "Експорт PDF" })).not.toBeInTheDocument();
  });

  it("для актуального плану (submitted) кнопка є, а підпис пояснює статус", async () => {
    renderPage();
    expect(await screen.findByRole("button", { name: "Експорт PDF" })).toBeEnabled();
    expect(screen.getByText(/Затвердження деканатом відбувається поза застосунком/)).toBeInTheDocument();
  });

  it("відповідь 409 PLAN_NOT_EXPORTABLE показується як помилка", async () => {
    server.use(
      http.get("*/api/v1/plans/:id/export", () =>
        HttpResponse.json(
          { code: "PLAN_NOT_EXPORTABLE", message: "Експортувати можна лише актуальний план", details: [] },
          { status: 409 },
        ),
      ),
    );
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Експорт PDF" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Не вдалося підготувати PDF");
    expect(saved).toEqual([]);
  });

  it("зберігає файл, а під час завантаження кнопка недоступна", async () => {
    server.use(
      http.get("*/api/v1/plans/:id/export", async () => {
        await delay(100);
        return new HttpResponse("%PDF-1.4", {
          headers: {
            "Content-Type": "application/pdf",
            "Content-Disposition": 'attachment; filename="plan-2026.pdf"',
          },
        });
      }),
    );
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Експорт PDF" }));
    expect(screen.getByRole("button", { name: "Готуємо PDF…" })).toBeDisabled();
    await waitFor(() => expect(saved).toEqual(["plan-2026.pdf"]));
    expect(await screen.findByRole("button", { name: "Експорт PDF" })).toBeEnabled();
  });

  it("помилка сервера показується, кнопка знову активна, файл не створюється", async () => {
    server.use(
      http.get("*/api/v1/plans/:id/export", () =>
        HttpResponse.json(
          { code: "INTERNAL_ERROR", message: "Збій сервера", details: [] },
          { status: 500, headers: { "X-Request-ID": "rid-5" } },
        ),
      ),
    );
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Експорт PDF" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Не вдалося підготувати PDF");
    expect(alert).toHaveTextContent("Код помилки: rid-5");
    expect(screen.getByRole("button", { name: "Експорт PDF" })).toBeEnabled();
    expect(saved).toEqual([]);
  });

  it("без прапорця plan_export кнопки немає", async () => {
    server.use(configHandler({ features: { ...configFixture().features, plan_export: false } }));
    renderPage();
    await screen.findByRole("heading", { name: /План на 2026\/2027/ });
    expect(screen.queryByRole("button", { name: "Експорт PDF" })).not.toBeInTheDocument();
  });
});
