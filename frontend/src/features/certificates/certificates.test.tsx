// Використання ШІ: файл створено за допомогою Claude Code (Anthropic) для issue #321. Перевірка: npm test.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter, Route, Routes } from "react-router";
import { useSession } from "../../auth/session";
import { db } from "../../mocks/db";
import { authResponse, configFixture } from "../../mocks/fixtures";
import { server } from "../../mocks/server";
import {
  certificateProgramFixture,
  certificateProgramHandler,
  certificateProgramsHandler,
  configHandler,
  directionsHandler,
} from "../../test/handlers";
import { DisciplineCard } from "../catalog/DisciplineCard";
import { PreferencesForm } from "../preferences/PreferencesForm";
import { defaultPreferences } from "../preferences/preferences";
import { CertificateDetailPage } from "./CertificateDetailPage";
import { CertificatesPage } from "./CertificatesPage";

const on = () =>
  configHandler({ features: { ...configFixture().features, certificate_programs: true } });

function renderAt(path: string, element: React.ReactNode, route = path) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={element} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  useSession.getState().setAuthenticated(authResponse());
  server.use(directionsHandler(["Data Science", "Cybersecurity"]));
});

describe("список програм", () => {
  it("показує програми з доступністю й напрямками", async () => {
    server.use(
      on(),
      certificateProgramsHandler([
        certificateProgramFixture(),
        certificateProgramFixture({ id: 2, title: "Cloud", availability: "UNAVAILABLE" }),
      ]),
    );
    renderAt("/certificates", <CertificatesPage />);
    expect(await screen.findByRole("heading", { name: "Data Engineering" })).toBeInTheDocument();
    expect(screen.getByText("Доступна цього року")).toBeInTheDocument();
    expect(screen.getByText("Недоступна цього року")).toBeInTheDocument();
    expect((await screen.findAllByText(/Data Science/)).length).toBe(2);
    expect(screen.getByRole("link", { name: "Деталі програми Cloud" })).toHaveAttribute(
      "href",
      "/certificates/2",
    );
  });

  it("порожній стан", async () => {
    server.use(on(), certificateProgramsHandler([]));
    renderAt("/certificates", <CertificatesPage />);
    expect(await screen.findByText("Сертифікатних програм поки немає.")).toBeInTheDocument();
  });

  it("помилка завантаження", async () => {
    server.use(
      on(),
      http.get("*/api/v1/certificate-programs", () =>
        HttpResponse.json({ code: "INTERNAL", message: "x", details: [] }, { status: 500 }),
      ),
    );
    renderAt("/certificates", <CertificatesPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Не вдалося завантажити програми");
  });

  it("не показує програми, поки функцію вимкнено", async () => {
    server.use(configHandler(), certificateProgramsHandler([certificateProgramFixture()]));
    renderAt("/certificates", <CertificatesPage />);
    expect(await screen.findByText("Сертифікатні програми поки що не ввімкнено.")).toBeInTheDocument();
    expect(screen.queryByText("Data Engineering")).not.toBeInTheDocument();
  });
});

describe("деталі програми", () => {
  const detail = {
    ...certificateProgramFixture({ availability: "UNAVAILABLE" }),
    courses: [
      { raw_title: "Бази даних", course_id: 120, match_status: "matched" as const },
      { raw_title: "Хмарні обчислення", course_id: null, match_status: "not_found" as const },
    ],
  };

  it("пояснює причину недоступності й показує склад", async () => {
    server.use(on(), certificateProgramHandler(detail));
    renderAt("/certificates/1", <CertificateDetailPage />, "/certificates/:id");
    expect(await screen.findByText("Хмарні обчислення")).toBeInTheDocument();
    expect(screen.getByText(/у каталозі САЗ немає 1 дисциплін/)).toBeInTheDocument();
    expect(screen.getByText("Є в каталозі")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Сторінка програми/ })).toHaveAttribute(
      "href",
      "https://example.org/programs/1",
    );
  });

  it("не рендерить небезпечне посилання на джерело", async () => {
    server.use(
      on(),
      certificateProgramHandler({ ...detail, source_url: "javascript:alert(1)" }),
    );
    renderAt("/certificates/1", <CertificateDetailPage />, "/certificates/:id");
    await screen.findByText("Хмарні обчислення");
    expect(screen.queryByRole("link", { name: /Сторінка програми/ })).not.toBeInTheDocument();
  });

  it("404 дає зрозуміле повідомлення", async () => {
    server.use(
      on(),
      http.get("*/api/v1/certificate-programs/:id", () =>
        HttpResponse.json(
          { code: "CERTIFICATE_PROGRAM_NOT_FOUND", message: "x", details: [] },
          { status: 404 },
        ),
      ),
    );
    renderAt("/certificates/9", <CertificateDetailPage />, "/certificates/:id");
    expect(await screen.findByRole("alert")).toHaveTextContent("Програму не знайдено.");
  });
});

describe("вибір програми в побажаннях", () => {
  function renderForm() {
    return renderAt("/p", <PreferencesForm year={2026} />);
  }

  beforeEach(() => {
    db.me = {
      ...db.me,
      student: { ...db.me.student!, course_year: 3, onboarding_required: false },
    };
    server.use(
      on(),
      certificateProgramsHandler([
        certificateProgramFixture(),
        certificateProgramFixture({ id: 2, title: "Cloud", availability: "UNAVAILABLE" }),
      ]),
    );
  });

  it("недоступну програму вибрати не можна, доступну можна зберегти", async () => {
    // Використання ШІ: Codex додав обов'язковий напрямок до фікстури (#289). Перевірка: Vitest.
    db.preferences[2026] = { ...defaultPreferences(2026), direction_ids: [1], wants_certificate: true };
    renderForm();
    const cloud = await screen.findByRole("radio", { name: /Cloud/ });
    expect(cloud).toBeDisabled();
    const available = screen.getByRole("radio", { name: /Data Engineering/ });
    await userEvent.click(available);
    expect(available).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Зберегти побажання" }));
    await waitFor(() => expect(db.preferences[2026]!.certificate_program_id).toBe(1));
  });

  it("повторно відкриває збережений вибір і попереджає про недоступну програму", async () => {
    db.preferences[2026] = {
      ...defaultPreferences(2026),
      wants_certificate: true,
      certificate_program_id: 2,
    };
    renderForm();
    expect(await screen.findByRole("radio", { name: /Cloud/ })).toBeChecked();
    expect(screen.getByText(/Збережена програма більше недоступна/)).toBeInTheDocument();
  });

  it("вимкнення перемикача скидає вибір програми", async () => {
    db.preferences[2026] = {
      ...defaultPreferences(2026),
      wants_certificate: true,
      certificate_program_id: 1,
    };
    renderForm();
    await screen.findByRole("radio", { name: /Data Engineering/ });
    await userEvent.click(screen.getByRole("switch", { name: /Підібрати сертифікатну програму/ }));
    expect(screen.queryByRole("radio")).not.toBeInTheDocument();
  });

  it("клавіатура: радіокнопки вибираються стрілками", async () => {
    db.preferences[2026] = { ...defaultPreferences(2026), wants_certificate: true };
    renderForm();
    const first = await screen.findByRole("radio", { name: /Data Engineering/ });
    first.focus();
    await userEvent.keyboard(" ");
    expect(first).toBeChecked();
  });
});

describe("картка дисципліни в каталозі", () => {
  it("показує, у які сертифікати входить дисципліна, з посиланням на програми", () => {
    renderAt(
      "/catalog",
      <DisciplineCard
        discipline={{
          id: 1,
          title: "Бази даних",
          description: "Реляційні БД.",
          discipline_type: "elective",
          instructor: "Петренко І. М.",
          recommended_year: 2,
          trimester: 1,
          credits: 5,
          directions: [],
          certificate_programs: ["Data Engineering"],
        }}
      />,
    );
    expect(screen.getByText(/Входить у сертифікат/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Data Engineering" })).toHaveAttribute(
      "href",
      "/certificates",
    );
  });
});
