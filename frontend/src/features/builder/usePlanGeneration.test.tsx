// Використання ШІ: Codex додав перевірку відновлення генерації; перевірка: Vitest.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { server } from "../../mocks/server";
import { usePlanGeneration } from "./usePlanGeneration";

it("відновлює задачу студента і року без повторного POST", async () => {
  sessionStorage.setItem("ai-generation:42:2026", "77");
  const get = vi.fn(() => HttpResponse.json({ id: 77, status: "pending", plan_id: null, notices: [] }));
  const post = vi.fn(() => new HttpResponse(null, { status: 500 }));
  server.use(http.get("*/api/v1/plan-generations/77", get), http.post("*/api/v1/plan-generations", post));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const { result } = renderHook(() => usePlanGeneration("42:2026", true), { wrapper });
  await waitFor(() => expect(result.current.generation?.id).toBe(77));
  expect(get).toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});

// Використання ШІ: Codex перевірив видимість вкладки та ізоляцію користувача; перевірка: Vitest.
it("не опитує задачу в прихованій вкладці", async () => {
  sessionStorage.setItem("ai-generation:42:2026", "77");
  const visibility = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  const get = vi.fn(() => HttpResponse.json({ id: 77, status: "pending", plan_id: null, notices: [] }));
  server.use(http.get("*/api/v1/plan-generations/77", get));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const view = renderHook(() => usePlanGeneration("42:2026", true), { wrapper });
  await new Promise((resolve) => setTimeout(resolve, 100));
  expect(get).not.toHaveBeenCalled();
  visibility.mockReturnValue("visible");
  document.dispatchEvent(new Event("visibilitychange"));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  view.unmount();
  visibility.mockRestore();
});

it("не відновлює задачу іншого студента", async () => {
  sessionStorage.setItem("ai-generation:41:2026", "77");
  const get = vi.fn(() => new HttpResponse(null, { status: 500 }));
  server.use(http.get("*/api/v1/plan-generations/77", get));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  const view = renderHook(() => usePlanGeneration("42:2026", true), { wrapper });
  await new Promise((resolve) => setTimeout(resolve, 100));
  expect(get).not.toHaveBeenCalled();
  view.unmount();
});
