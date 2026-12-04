// Використання ШІ: Codex додав регресію серверного прогнозу кредитів #288; перевірка: Vitest.
// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: npm test (тести спершу впали).
// Codex уточнив підсумок кредитів і живу валідацію. Перевірка — фронтенд-тести.
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
import { render, screen, within } from "@testing-library/react";
import type { Credits, PlanItem, PlanValidationResponse, RuleIssue } from "../../api/types";
import type { BuilderPlan } from "./plan";
import { SummaryStrip } from "./SummaryStrip";

const credits: Credits = {
  total_used: 118.5,
  total_limit: 240,
  free_choice_used: 9,
  free_choice_limit: 25,
  professional_used: 27,
  professional_limit: 54,
};

const item = (id: number, credits: number, free = false): PlanItem => ({
  course_id: id,
  title: `Дисципліна ${id}`,
  trimester: 1,
  credits,
  is_free_elective: free,
});

const planWith = (items: PlanItem[]): BuilderPlan => ({
  academic_year: 2026,
  course: 3,
  load_levels: { autumn: "medium", spring: "medium", summer: "medium" },
  items,
});

function validation(
  overrides: Partial<PlanValidationResponse> & {
    total?: number;
    used?: number;
    program?: number;
    professional?: number;
    year?: number;
  } = {},
): PlanValidationResponse {
  const { total = 0, used = 0, program = total, professional = total, year = total, ...rest } =
    overrides;
  return {
    valid: true,
    errors: [],
    warnings: [],
    summary: {
      total_credits: total,
      free_elective_credits: 0,
      free_elective_used_all_years: used,
      free_elective_remaining: 25 - used,
      total_credits_used_all_years: program,
      professional_credits_used_all_years: professional,
      year_total_credits: year,
      workload_complete: true,
      credits_by_trimester: { "1": total, "2": 0, "3": 0 },
    },
    ...rest,
  };
}

const issue = (code: string, message = "повідомлення сервера"): RuleIssue => ({
  code,
  message,
  field: null,
});
const bar = (name: string) => screen.getByRole("progressbar", { name });
/** Число й підпис «з N» лежать у різних елементах, тож перевіряємо текст їхнього спільного контейнера. */
const metric = (suffix: string, full: string) =>
  expect(screen.getByText(suffix).parentElement).toHaveTextContent(full);

describe("SummaryStrip: числа", () => {
  it("порожній план без перевірки показує нулі", () => {
    render(
      <SummaryStrip
        plan={planWith([])}
        validation={undefined}
        credits={credits}
        normativeCredits={0}
      />,
    );
    metric("із 57–60", "0 із 57–60");
    expect(bar("Кредитів за рік")).toHaveAttribute("aria-valuenow", "0");
    expect(screen.getByText("Перевірка ще не завершена")).toBeInTheDocument();
  });

  it("після очищення плану ігнорує попередню перевірку", () => {
    render(
      <SummaryStrip
        plan={planWith([])}
        validation={validation({
          total: 31,
          used: 25,
          errors: [issue("FREE_ELECTIVE_LIMIT_EXCEEDED")],
        })}
        credits={credits}
        normativeCredits={0}
        showIssues
      />,
    );
    metric("із 57–60", "0 із 57–60");
    metric("з 25", "9 з 25");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("кредити за рік це вибіркові з документа деканату разом з нормативними", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 31)])}
        validation={validation({ total: 31, year: 58 })}
        credits={credits}
        normativeCredits={27}
      />,
    );
    metric("із 57–60", "58 із 57–60");
    expect(bar("Кредитів за рік")).toHaveStyle({ width: "96.66666666666667%" });
  });

  it("вільний вибір за весь час поєднує історію та поточний план", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 5), item(2, 3, true)])}
        validation={validation({ total: 8, used: 3 })}
        credits={credits}
        normativeCredits={0}
      />,
    );
    metric("з 25", "12 з 25");
    expect(bar("Вільний вибір")).toHaveStyle({ width: "48%" });
  });

  it("без відповіді сервера вільний вибір рахується на клієнті з профілю та плану", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 5), item(2, 3, true)])}
        validation={undefined}
        credits={credits}
        normativeCredits={0}
      />,
    );
    metric("з 25", "12 з 25");
  });

  it("профорієнтовні враховують профорієнтовні кредити цього плану", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 5), item(2, 3, true)])}
        validation={undefined}
        credits={credits}
        normativeCredits={0}
      />,
    );
    metric("з 54", "32 з 54");
  });
});

describe("SummaryStrip: помилки й попередження", () => {
  it("помилка ліміту вільного вибору показується українською в alert", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 5), item(2, 26, true)])}
        validation={validation({ total: 31, errors: [issue("FREE_ELECTIVE_LIMIT_EXCEEDED")] })}
        credits={credits}
        normativeCredits={27}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Перевищено ліміт вільного вибору (25 кредитів)",
    );
  });

  it("невідомий код показує повідомлення сервера", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 5)])}
        validation={validation({ total: 5, errors: [issue("SOMETHING_NEW", "Нове правило")] })}
        credits={credits}
        normativeCredits={0}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Нове правило");
  });

  it("попередження про низьке навантаження не є помилкою", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 31)])}
        validation={validation({ total: 31, warnings: [issue("LOW_LOAD_FUTURE_INCREASE")] })}
        credits={credits}
        normativeCredits={27}
      />,
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.getAllByText("Низьке навантаження: наступні роки зростуть").length,
    ).toBeGreaterThan(0);
  });

  it("лічильник плашки дорівнює сумі помилок і попереджень", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 31)])}
        validation={validation({
          total: 31,
          errors: [issue("DUPLICATE_COURSE")],
          warnings: [issue("LOW_LOAD_FUTURE_INCREASE")],
        })}
        credits={credits}
        normativeCredits={27}
      />,
    );
    expect(within(screen.getByTestId("issues-count")).getByText("2")).toBeInTheDocument();
  });

  it("серверний річний підсумок і попередження мають пріоритет", () => {
    render(
      <SummaryStrip
        plan={planWith([item(1, 5)])}
        validation={validation({
          total: 5,
          year: 56.9,
          warnings: [issue("YEAR_CREDITS_BELOW_MIN", "Сервер: 56,9 кредитів")],
        })}
        credits={credits}
        normativeCredits={100}
      />,
    );
    metric("із 57–60", "56,9 із 57–60");
    expect(screen.getAllByText("Сервер: 56,9 кредитів").length).toBeGreaterThan(0);
  });

  it("показує неповні години та дисципліни без даних", () => {
    const result = validation();
    result.valid = false;
    result.summary.workload_by_trimester = {
      "1": {
        known_weekly_hours: 4,
        complete: false,
        level: null,
        missing_courses: [{ course_id: 2, title: "Алгоритми", source: "deanery" }],
      },
    };
    render(
      <SummaryStrip
        plan={planWith([item(1, 5)])}
        validation={result}
        credits={credits}
        normativeCredits={0}
      />,
    );
    expect(screen.getByText("4 год/тиждень · неповні дані")).toBeInTheDocument();
    expect(screen.getByText("Без годин: Алгоритми")).toBeInTheDocument();
    expect(screen.queryByText("Усе гаразд")).not.toBeInTheDocument();
  });
});

describe("SummaryStrip: показ перевірок лише після спроби зберегти", () => {
  const props = {
    plan: planWith([item(1, 3, true)]),
    validation: validation({
      total: 3,
      errors: [issue("ONLY_FREE_ELECTIVES")],
      warnings: [issue("LOW_LOAD_FUTURE_INCREASE"), issue("YEAR_CREDITS_BELOW_MIN", "За рік менше 57 кредитів")],
    }),
    credits,
    normativeCredits: 0,
  };

  it("showIssues=false: ні помилок, ні попереджень, ні «Є попередження»", () => {
    render(<SummaryStrip {...props} showIssues={false} />);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText(/менше 57 кредитів/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Є попередження/)).not.toBeInTheDocument();
    expect(screen.getByText("Виконаються під час збереження")).toBeInTheDocument();
  });

  it("showIssues=true показує їх, як і раніше", () => {
    render(<SummaryStrip {...props} showIssues />);
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Оберіть хоча б одну профорієнтовну дисципліну",
    );
    expect(screen.getByText(/менше 57 кредитів/)).toBeInTheDocument();
  });
});
