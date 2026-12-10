// Використання ШІ: Codex додав браузерну регресію #299. Команда перевірки — у workflow Release acceptance E2E.
// Claude Code узгодив кредити сценарію з вимогою документів і досяжністю 240; очікувані суми беруться з фікстури.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const { test } = require("node:test");
const { chromium } = require("playwright-core");

const origin = "http://127.0.0.1:5173";
const firstCourse = "Функціональне програмування";
const secondCourse = "Основи кібербезпеки";
const freeCourse = "Управління цифровим продуктом";

function responseFor(page, path, method) {
  return page.waitForResponse(
    (response) => new URL(response.url()).pathname === `/api/v1${path}`
      && response.request().method() === method,
  );
}

async function saveDraft(page, year, expectedCategories) {
  await page.goto(`/path/create?year=${year}`);
  for (const title of Object.keys(expectedCategories)) {
    await page.getByRole("button", { name: `Додати ${title}`, exact: true }).click();
  }
  const [response] = await Promise.all([
    responseFor(page, "/plans", "POST"),
    page.getByRole("button", { name: "Зберегти чернетку" }).click(),
  ]);
  assert.equal(response.status(), 201, await response.text());
  const plan = await response.json();
  assert.equal(plan.status, "draft");
  assert.deepEqual(
    Object.fromEntries(plan.items.map(({ title, is_free_elective }) => [title, is_free_elective])),
    expectedCategories,
  );
  await page.waitForURL((url) => url.searchParams.get("plan") === String(plan.id));
  return plan.id;
}

async function selectDraft(page, id) {
  await page.getByTestId(`plan-${id}`).getByRole("link", { name: "Редагувати" }).click();
  await page.getByRole("button", { name: "Зробити актуальним" }).click();
  const dialog = page.getByRole("dialog", { name: "Зробити план актуальним?" });
  await dialog.getByText(/враховуватимуться в прогнозах наступних років/).waitFor();
  const [response] = await Promise.all([
    responseFor(page, `/plans/${id}/submit`, "POST"),
    dialog.getByRole("button", { name: "Зробити актуальним" }).click(),
  ]);
  return response;
}

async function projectCredits(page, year, expectedCredits) {
  await page.goto(`/path/create?year=${year}`);
  const [response] = await Promise.all([
    responseFor(page, "/plans/validate", "POST"),
    page.getByRole("button", { name: `Додати ${secondCourse}`, exact: true }).click(),
  ]);
  assert.equal(response.status(), 200, await response.text());
  const { summary } = await response.json();
  assert.equal(summary.total_credits_used_all_years, expectedCredits);
  await page.getByRole("progressbar", { name: "Кредитів за програму", exact: true })
    .and(page.locator(`[aria-valuenow="${expectedCredits}"]`)).waitFor();
  await page.getByRole("button", { name: `Прибрати ${secondCourse}`, exact: true }).click();
  await page.getByText("Є незбережені зміни", { exact: true }).waitFor({ state: "hidden" });
}

test("manual plans persist across refresh and only the selected plan changes the credit forecast", {
  timeout: 90_000,
}, async (t) => {
  const fixture = JSON.parse(execFileSync(
    process.env.E2E_PYTHON || "python",
    ["-m", "tests.e2e.seed_release_acceptance"],
    { encoding: "utf8" },
  ));
  const browser = await chromium.launch();
  t.after(() => browser.close());

  const context = await browser.newContext({ baseURL: origin });
  await context.addCookies([{
    ...fixture.cookie,
    domain: new URL(origin).hostname,
    httpOnly: true,
    sameSite: "Lax",
  }]);
  const page = await context.newPage();
  page.setDefaultTimeout(12_000);
  const { year } = fixture;
  // Історія 1 курсу входить у кредити за програму; нормативні кредити року додаються після вибору плану
  const base = fixture.history_credits;
  const selectedTotal = base + fixture.normative_credits + 5 + 3;

  await page.goto("/");
  await page.waitForURL("**/onboarding");
  await page.getByRole("group", { name: "Курс" }).getByRole("button", { name: "2", exact: true }).click();
  const specialtyField = page.getByLabel("Спеціальність");
  if ((await specialtyField.evaluate((el) => el.tagName)) === "SELECT") {
    await specialtyField.selectOption(fixture.specialty);
  } else {
    await specialtyField.fill(fixture.specialty);
  }
  await page.getByRole("button", { name: "Продовжити" }).click();
  await page.waitForURL(`${origin}/`);

  await projectCredits(page, year + 1, base + 4);
  const first = await saveDraft(page, year, { [firstCourse]: false, [freeCourse]: true });
  const second = await saveDraft(page, year, { [secondCourse]: false });
  assert.notEqual(first, second);
  await projectCredits(page, year + 1, base + 4);

  await page.goto("/path/saved");
  await page.getByTestId(`plan-${first}`).waitFor();
  const [refresh] = await Promise.all([
    responseFor(page, "/auth/refresh", "POST"),
    page.reload(),
  ]);
  assert.equal(refresh.status(), 200);
  for (const id of [first, second]) {
    await page.getByTestId(`plan-${id}`).getByText("Чернетка", { exact: true }).waitFor();
  }

  const selected = await selectDraft(page, first);
  assert.equal(selected.status(), 200, await selected.text());
  assert.equal((await selected.json()).status, "submitted");
  await page.waitForURL("**/path/plan");
  await page.getByTestId(`plan-${first}`).getByText("Актуальний план", { exact: true }).waitFor();

  await page.getByRole("link", { name: "Збережені плани", exact: true }).click();
  const conflict = await selectDraft(page, second);
  assert.equal(conflict.status(), 409, await conflict.text());
  assert.equal((await conflict.json()).code, "ACTIVE_PLAN_ALREADY_EXISTS");
  await page.getByRole("alert").getByText(/На цей навчальний рік уже є актуальний план/).waitFor();

  await page.goto("/path/saved");
  await page.getByTestId(`plan-${second}`).getByText("Чернетка", { exact: true }).waitFor();
  const [profile] = await Promise.all([responseFor(page, "/me", "GET"), page.goto("/")]);
  assert.equal(profile.status(), 200, await profile.text());
  const { student } = await profile.json();
  assert.equal(student.credits.total_used, selectedTotal);
  assert.equal(student.credits.free_choice_used, 3);
  assert.equal(student.credits.professional_used, 5);
  await projectCredits(page, year + 1, selectedTotal + 4);
});
