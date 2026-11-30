// Використання ШІ: Codex додав регресії #324; перевірка: red/green Vitest.
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { delay, http, HttpResponse } from "msw";
import type { Instructor } from "../../api/types";
import { server } from "../../mocks/server";
import { InstructorPicker } from "./InstructorPicker";

const teacher = { id: 7, full_name: "Петренко І. М." };
function page(instructors: Instructor[], more = false) {
  return HttpResponse.json({
    instructors,
    pagination: { limit: 10, offset: 0, total: instructors.length, has_more: more },
  });
}
function mount(selected: number[] = [], other: number[] = [], disabled = false) {
  function Picker() {
    const [ids, setIds] = useState(selected);
    return (
      <InstructorPicker
        disabled={disabled}
        title="Бажані викладачі"
        searchLabel="Пошук викладача"
        selectedIds={ids}
        otherIds={other}
        names={new Map([[7, teacher.full_name]])}
        onAdd={(item) => setIds((current) => [...current, item.id])}
        onRemove={(id) => setIds((current) => current.filter((item) => item !== id))}
      />
    );
  }
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Picker />
    </QueryClientProvider>,
  );
  return screen.getByRole("searchbox", { name: "Пошук викладача" });
}
beforeEach(() => server.use(http.get("*/api/v1/instructors", () => page([teacher]))));

it("пояснює вибір по одному і не зберігає набраний текст як викладача", async () => {
  const input = mount();
  expect(input).toHaveAccessibleDescription(/щонайменше 2 символи/);
  expect(screen.getByText(/Додавайте викладачів по одному/)).toBeInTheDocument();
  await userEvent.type(input, "Пет");
  await screen.findByRole("button", { name: `Додати ${teacher.full_name}` });
  expect(
    screen.queryByRole("button", { name: `Прибрати ${teacher.full_name}` }),
  ).not.toBeInTheDocument();
});
it("показує очікування під час debounce та мережевого запиту", async () => {
  let finish!: () => void;
  const pending = new Promise<void>((resolve) => {
    finish = resolve;
  });
  server.use(
    http.get("*/api/v1/instructors", async () => {
      await pending;
      return page([teacher]);
    }),
  );
  const input = mount();
  try {
    await userEvent.type(input, "Пет");
    expect(screen.getByRole("status")).toHaveTextContent("Шукаємо викладачів…");
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 550));
    });
    expect(screen.getByRole("status")).toHaveTextContent("Шукаємо викладачів…");
  } finally {
    finish();
  }
  await screen.findByRole("button", { name: `Додати ${teacher.full_name}` });
});
it("пояснює відсутність збігів", async () => {
  server.use(http.get("*/api/v1/instructors", () => page([])));
  await userEvent.type(mount(), "Невідомий");
  expect(await screen.findByText(/Викладачів не знайдено/)).toBeInTheDocument();
});
it("відрізняє відсутність збігів від уже доданих викладачів", async () => {
  await userEvent.type(mount([], [7]), "Пет");
  expect(await screen.findByText(/Усі знайдені викладачі вже додані/)).toBeInTheDocument();
  expect(screen.getByText(/спочатку приберіть його/)).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: `Додати ${teacher.full_name}` }),
  ).not.toBeInTheDocument();
});
it("дозволяє повторити невдалий пошук без втрати запиту", async () => {
  server.use(http.get("*/api/v1/instructors", () => new HttpResponse(null, { status: 503 })));
  const input = mount();
  await userEvent.type(input, "Пет");
  expect(await screen.findByRole("alert")).toHaveTextContent("Не вдалося завантажити викладачів");
  server.use(http.get("*/api/v1/instructors", () => page([teacher])));
  await userEvent.click(screen.getByRole("button", { name: "Повторити пошук" }));
  await screen.findByRole("button", { name: `Додати ${teacher.full_name}` });
  expect(input).toHaveValue("Пет");
});
it("ховає старі результати відразу після зміни або скорочення запиту", async () => {
  const input = mount();
  await userEvent.type(input, "Пет");
  await screen.findByRole("button", { name: `Додати ${teacher.full_name}` });
  await userEvent.type(input, "р");
  expect(
    screen.queryByRole("button", { name: `Додати ${teacher.full_name}` }),
  ).not.toBeInTheDocument();
  await userEvent.clear(input);
  await userEvent.type(input, "П");
  expect(
    screen.queryByRole("button", { name: `Додати ${teacher.full_name}` }),
  ).not.toBeInTheDocument();
});
it("ігнорує пізню відповідь на попередній пошук", async () => {
  server.use(
    http.get("*/api/v1/instructors", async ({ request }) => {
      const query = new URL(request.url).searchParams.get("q");
      if (query === "Пет") {
        await delay(850);
        return page([teacher]);
      }
      return page([{ id: 8, full_name: "Гончар В. Т." }]);
    }),
  );
  const input = mount();
  await userEvent.type(input, "Пет");
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 550));
  });
  await userEvent.clear(input);
  await userEvent.type(input, "Гон");
  await screen.findByRole("button", { name: "Додати Гончар В. Т." });
  expect(
    screen.queryByRole("button", { name: `Додати ${teacher.full_name}` }),
  ).not.toBeInTheDocument();
});
it("очищає поле, повертає фокус і дозволяє обрати наступного викладача клавіатурою", async () => {
  const input = mount();
  await userEvent.type(input, "Пет");
  const add = await screen.findByRole("button", { name: `Додати ${teacher.full_name}` });
  await userEvent.tab();
  expect(add).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(input).toHaveValue("");
  expect(input).toHaveFocus();
  expect(screen.getByRole("button", { name: `Прибрати ${teacher.full_name}` })).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent(/Додано/);
  await userEvent.tab();
  await userEvent.keyboard("{Enter}");
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: `Прибрати ${teacher.full_name}` }),
    ).not.toBeInTheDocument(),
  );
});
it("підказує уточнити пошук, якщо API має наступну сторінку", async () => {
  server.use(http.get("*/api/v1/instructors", () => page([teacher], true)));
  await userEvent.type(mount(), "Пет");
  expect(await screen.findByText(/Є інші збіги/)).toBeInTheDocument();
});

it("блокує редагування списків під час збереження побажань", () => {
  const input = mount([7], [], true);
  expect(input).toBeDisabled();
  expect(screen.getByRole("button", { name: `Прибрати ${teacher.full_name}` })).toBeDisabled();
});

it("озвучує видалення вибраного викладача під час пошуку іншого", async () => {
  server.use(http.get("*/api/v1/instructors", () => page([{ id: 8, full_name: "Гончар В. Т." }])));
  await userEvent.type(mount([7]), "Гон");
  await screen.findByRole("button", { name: "Додати Гончар В. Т." });
  await userEvent.click(screen.getByRole("button", { name: `Прибрати ${teacher.full_name}` }));
  expect(screen.getByRole("status")).toHaveTextContent(/Прибрано:.*Петренко/);
});
