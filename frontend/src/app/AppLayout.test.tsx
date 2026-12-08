// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: npm test (тести спершу впали).
// Тести пункту «Сертифікати» (#321) додано за допомогою Claude Code. Перевірка: npm test.
// Codex оновив тест перенесення імені. Перевірка: AppLayout.test.tsx.
import { render, screen } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { AppLayout } from "./AppLayout";
import type { Role } from "./nav";

function renderLayout(
  role: Role,
  initialPath = "/",
  userName = "Владислав",
  certificatesEnabled = false,
) {
  const router = createMemoryRouter(
    [
      {
        element: (
          <AppLayout
            role={role}
            userName={userName}
            onSignOut={() => {}}
            certificatesEnabled={certificatesEnabled}
          />
        ),
        children: [
          { path: "/", element: <p>головна</p> },
          { path: "/catalog", element: <p>каталог</p> },
        ],
      },
    ],
    { initialEntries: [initialPath] },
  );
  render(<RouterProvider router={router} />);
}

describe("AppLayout", () => {
  it("пункт «Сертифікати» з'являється лише коли функцію ввімкнено", () => {
    renderLayout("student");
    expect(screen.queryByRole("link", { name: "Сертифікати" })).not.toBeInTheDocument();
  });

  it("показує «Сертифікати» студенту, коли функцію ввімкнено", () => {
    renderLayout("student", "/", "Владислав", true);
    expect(screen.getByRole("link", { name: "Сертифікати" })).toHaveAttribute(
      "href",
      "/certificates",
    );
  });

  it("не показує «Адмінка» студенту", () => {
    renderLayout("student");
    expect(screen.getByRole("link", { name: "Профіль" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Адмінка" })).not.toBeInTheDocument();
  });

  it("показує «Адмінка» адміністратору", () => {
    renderLayout("admin");
    expect(screen.getByRole("link", { name: "Адмінка" })).toBeInTheDocument();
  });

  it("позначає лише поточний маршрут як aria-current", () => {
    renderLayout("student", "/catalog");
    expect(screen.getByRole("link", { name: "Каталог дисциплін" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: "Профіль" })).not.toHaveAttribute("aria-current");
  });

  it("показує ім'я користувача й вміст маршруту", () => {
    renderLayout("student");
    expect(screen.getByText("Владислав")).toBeInTheDocument();
    expect(screen.getByText("головна")).toBeInTheDocument();
  });

  it("дуже довге ім'я переноситься, а «Вийти» і аватар не стискаються", () => {
    const long = "Олександра-Вікторія Вишневська-Коваленко-Голощапова-Сердюченко-Прокопенко Гнатюк";
    renderLayout("student", "/", long);
    expect(screen.getByText(long)).not.toHaveClass("truncate");
    expect(screen.getByText(long)).toHaveClass("wrap-anywhere");
    expect(screen.getByRole("button", { name: "Вийти" })).toHaveClass("shrink-0");
    expect(screen.getByText("ОГ")).toHaveClass("shrink-0");
  });

  it("перше посилання — «Перейти до вмісту», яке веде на main", () => {
    renderLayout("student");
    const skip = screen.getAllByRole("link")[0]!;
    expect(skip).toHaveTextContent("Перейти до вмісту");
    expect(skip).toHaveAttribute("href", "#main");
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main");
    expect(main).toHaveAttribute("tabindex", "-1");
  });
});
