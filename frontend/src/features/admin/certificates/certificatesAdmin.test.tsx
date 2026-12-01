// Використання ШІ: файл створено за допомогою Claude Code (Anthropic) для issue #321. Перевірка: npm test.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router";
import { useSession } from "../../../auth/session";
import { authResponse } from "../../../mocks/fixtures";
import { server } from "../../../mocks/server";
import { CertificatesAdminPage } from "./CertificatesAdminPage";

const program = (overrides = {}) => ({
  id: 7,
  title: "Data Engineering",
  source_url: "https://example.org/p",
  availability: "UNAVAILABLE",
  hidden: false,
  direction_ids: [],
  course_count: 3,
  unmatched_count: 2,
  courses: [
    {
      id: 501,
      raw_title: "Бази даних",
      course_id: 120,
      course_title: "Бази даних",
      match_status: "matched",
      candidates: [],
    },
    {
      id: 502,
      raw_title: "Хмарні обчислення",
      course_id: null,
      course_title: null,
      match_status: "ambiguous",
      candidates: [{ id: 130, title: "Хмарні технології" }],
    },
    {
      id: 503,
      raw_title: "Квантова магія",
      course_id: null,
      course_title: null,
      match_status: "not_found",
      candidates: [],
    },
  ],
  ...overrides,
});

const list = (programs: unknown[]) =>
  http.get("*/api/v1/admin/certificate-programs", () =>
    HttpResponse.json({ certificate_programs: programs }),
  );

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <CertificatesAdminPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => useSession.getState().setAuthenticated(authResponse()));

describe("адмінська звірка сертифікатів", () => {
  it("показує статуси, кандидатів і підсумок незвірених позицій", async () => {
    server.use(list([program()]));
    renderPage();
    expect(await screen.findByRole("heading", { name: "Data Engineering" })).toBeInTheDocument();
    expect(screen.getByText("Недоступна")).toBeInTheDocument();
    expect(screen.getByText(/не звірено: 2/)).toBeInTheDocument();
    expect(screen.getByText("Потрібне рішення")).toBeInTheDocument();
    expect(screen.getByText("Немає в каталозі")).toBeInTheDocument();
    expect(screen.getByText("Схожих дисциплін у каталозі немає.")).toBeInTheDocument();
  });

  it("звіряє запис із кандидатом і надсилає course_id", async () => {
    let body: unknown;
    server.use(
      list([program()]),
      http.put("*/api/v1/admin/certificate-programs/7/courses/502", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ status: "ok" });
      }),
    );
    renderPage();
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Звірити «Хмарні обчислення» з «Хмарні технології»",
      }),
    );
    await waitFor(() => expect(body).toEqual({ course_id: 130 }));
  });

  it("скасовує звірку надсиланням null", async () => {
    let body: unknown;
    server.use(
      list([program()]),
      http.put("*/api/v1/admin/certificate-programs/7/courses/501", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ status: "ok" });
      }),
    );
    renderPage();
    await userEvent.click(
      await screen.findByRole("button", { name: "Скасувати звірку: Бази даних" }),
    );
    await waitFor(() => expect(body).toEqual({ course_id: null }));
  });

  it("показує помилку сервера при звірці", async () => {
    server.use(
      list([program()]),
      http.put("*/api/v1/admin/certificate-programs/7/courses/502", () =>
        HttpResponse.json(
          {
            code: "COURSE_NOT_PUBLISHED",
            message: "Дисципліна має існувати й бути опублікованою",
            details: [],
          },
          { status: 422 },
        ),
      ),
    );
    renderPage();
    await userEvent.click(
      await screen.findByRole("button", { name: /Звірити «Хмарні обчислення»/ }),
    );
    expect(
      await screen.findByText("Дисципліна має існувати й бути опублікованою"),
    ).toBeInTheDocument();
  });

  it("приховує й показує програму", async () => {
    let body: unknown;
    server.use(
      list([program({ hidden: true })]),
      http.patch("*/api/v1/admin/certificate-programs/7", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ status: "ok" });
      }),
    );
    renderPage();
    expect(await screen.findByText("Прихована")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Показати студентам" }));
    await waitFor(() => expect(body).toEqual({ hidden: false }));
  });

  it("порожній стан і помилка завантаження", async () => {
    server.use(list([]));
    const view = renderPage();
    expect(await screen.findByText(/програм ще немає/)).toBeInTheDocument();
    view.unmount();
    server.use(
      http.get("*/api/v1/admin/certificate-programs", () =>
        HttpResponse.json({ code: "INTERNAL", message: "x", details: [] }, { status: 500 }),
      ),
    );
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("Не вдалося завантажити програми");
  });
});
