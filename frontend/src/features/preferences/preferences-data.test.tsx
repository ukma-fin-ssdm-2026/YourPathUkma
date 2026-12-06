// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: npm test (тести спершу впали).
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { http, HttpResponse } from "msw";
import { setAccessToken } from "../../api/token";
import { server } from "../../mocks/server";
import { instructorsHandler } from "../../test/handlers";
import {
  MAX_DIRECTIONS,
  defaultPreferences,
  hasLowLoad,
  moveInstructor,
  toggleDirection,
} from "./preferences";
import {
  useInstructorNames,
  useInstructors,
  usePreferences,
  useSavePreferences,
} from "./usePreferences";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => setAccessToken("t"));

describe("чисті функції побажань", () => {
  it("toggleDirection додає, знімає й не перевищує ліміт", () => {
    expect(MAX_DIRECTIONS).toBe(3);
    expect(toggleDirection([1, 2], 3)).toEqual([1, 2, 3]);
    expect(toggleDirection([1, 2, 3], 4)).toEqual([1, 2, 3]);
    expect(toggleDirection([1, 2], 1)).toEqual([2]);
    expect(toggleDirection([1, 2, 3], 2)).toEqual([1, 3]);
  });

  it("moveInstructor переносить між списками без дубліката", () => {
    const base = { preferred_instructor_ids: [7], unwanted_instructor_ids: [12] };
    expect(moveInstructor(base, 7, "unwanted")).toEqual({
      preferred_instructor_ids: [],
      unwanted_instructor_ids: [12, 7],
    });
    expect(moveInstructor(base, 12, "preferred")).toEqual({
      preferred_instructor_ids: [7, 12],
      unwanted_instructor_ids: [],
    });
    expect(moveInstructor(base, 7, null)).toEqual({
      preferred_instructor_ids: [],
      unwanted_instructor_ids: [12],
    });
    expect(moveInstructor(base, 7, "preferred")).toEqual(base);
  });

  it("hasLowLoad бачить низьке навантаження в будь-якому триместрі", () => {
    expect(hasLowLoad({ autumn: "medium", spring: "high", summer: "low" })).toBe(true);
    expect(hasLowLoad({ autumn: "medium", spring: "high", summer: "medium" })).toBe(false);
  });

  it("defaultPreferences: усе середнє, вільний вибір дозволено", () => {
    expect(defaultPreferences(2026)).toEqual({
      academic_year: 2026,
      load_levels: { autumn: "medium", spring: "medium", summer: "medium" },
      direction_ids: [],
      include_free_electives: true,
      preferred_instructor_ids: [],
      unwanted_instructor_ids: [],
      wants_certificate: false,
      certificate_program_id: null,
    });
  });
});

describe("usePreferences / useSavePreferences", () => {
  it("404 PREFERENCES_NOT_FOUND дає значення за замовчуванням, а не помилку", async () => {
    const { result } = renderHook(() => usePreferences(2026), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual(defaultPreferences(2026));
  });

  it("збережені побажання повертаються при наступному читанні", async () => {
    const save = renderHook(() => useSavePreferences(2026), { wrapper });
    await act(async () => {
      await save.result.current.mutateAsync({ ...defaultPreferences(2026), direction_ids: [1, 2] });
    });
    const read = renderHook(() => usePreferences(2026), { wrapper });
    await waitFor(() => expect(read.result.current.data?.direction_ids).toEqual([1, 2]));
    expect(read.result.current.data?.updated_at).toBeTruthy();
  });

  // Використання ШІ: Codex перевірив межі та посилання напрямків у деморежимі (#289). Перевірка: Vitest.
  it.each([{ directionIds: [] }, { directionIds: [1, 2, 3, 4] }, { directionIds: [999] }])(
    "сервер відхиляє некоректні напрямки $directionIds з полем direction_ids",
    async ({ directionIds }) => {
      const { result } = renderHook(() => useSavePreferences(2026), { wrapper });
      await act(async () => {
        await expect(
          result.current.mutateAsync({ ...defaultPreferences(2026), direction_ids: directionIds }),
        ).rejects.toMatchObject({
          status: 422,
          details: [expect.objectContaining({ field: "direction_ids" })],
        });
      });
    },
  );

  it("сервер відхиляє викладача в обох списках: 422", async () => {
    const { result } = renderHook(() => useSavePreferences(2026), { wrapper });
    await act(async () => {
      await expect(
        result.current.mutateAsync({
          ...defaultPreferences(2026),
          direction_ids: [1],
          preferred_instructor_ids: [7],
          unwanted_instructor_ids: [7],
        }),
      ).rejects.toMatchObject({
        status: 422,
        details: [expect.objectContaining({ field: "preferred_instructor_ids" })],
      });
    });
  });
});

describe("useInstructors / useInstructorNames", () => {
  it("менше двох символів: запиту немає", () => {
    const { result } = renderHook(() => useInstructors("а"), { wrapper });
    expect(result.current.fetchStatus).toBe("idle");
  });

  it("від двох символів шле q і limit=10", async () => {
    const urls: URL[] = [];
    server.use(
      instructorsHandler([{ id: 7, full_name: "Петренко І. М." }], (url) => urls.push(url)),
    );
    const { result } = renderHook(() => useInstructors("Пет"), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.instructors[0]?.full_name).toBe("Петренко І. М.");
    expect(urls[0]!.searchParams.get("q")).toBe("Пет");
    expect(urls[0]!.searchParams.get("limit")).toBe("10");
  });

  it("useInstructorNames будує словник id → ПІБ", async () => {
    server.use(
      instructorsHandler([
        { id: 7, full_name: "Петренко І. М." },
        { id: 12, full_name: "Гончар В. Т." },
      ]),
    );
    const { result } = renderHook(() => useInstructorNames([7, 12]), { wrapper });
    await waitFor(() => expect(result.current.size).toBe(2));
    expect(result.current.get(12)).toBe("Гончар В. Т.");
  });

  it("пошук all має окремий кеш, а довідник знаходить імена на другій сторінці", async () => {
    server.use(
      http.get("*/api/v1/instructors", ({ request }) => {
        const query = new URL(request.url).searchParams;
        const offset = Number(query.get("offset"));
        const search = query.get("q") === "all";
        const instructor = search
          ? { id: 8, full_name: "Allison" }
          : { id: offset === 100 ? 101 : 1, full_name: "Ім’я з довідника" };
        return HttpResponse.json({
          instructors: [instructor],
          pagination: { limit: 100, offset, total: 101, has_more: !search && offset === 0 },
        });
      }),
    );
    const { result } = renderHook(
      () => ({
        directory: useInstructorNames([101]),
        search: useInstructors("all"),
      }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.directory.get(101)).toBe("Ім’я з довідника"));
    expect(result.current.search.data?.instructors).toEqual([{ id: 8, full_name: "Allison" }]);
  });
});
