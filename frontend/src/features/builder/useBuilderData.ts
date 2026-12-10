// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: data.test.tsx.
// Codex уточнив підсумок кредитів і живу валідацію. Перевірка — фронтенд-тести.
// Codex відокремив поля рекомендацій від тіла запису плану. Перевірка: Vitest.
// Claude Code додав allow_extended_credits до тіла плану 4 курсу. Перевірка: Vitest.
// Використання ШІ: Codex додав редагування AI-пропозицій до збереження й оновлення прогнозу після вибору (#293). Перевірка — Vitest.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { request } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { PlanResponse, PlanValidationResponse } from "../../api/types";
import { useDebouncedValue } from "../catalog/useDebouncedValue";
import { ME_KEY } from "../profile/useMe";
import type { BuilderPlan } from "./plan";

/**
 * Тіло, яке приймають POST /plans, PUT /plans/{id} і POST /plans/validate.
 * Для 4 курсу навантаження бекенд вираховує сам і відхиляє load_levels (LOAD_LEVELS_NOT_ALLOWED).
 */
export function planPayload(plan: BuilderPlan) {
  const { load_levels, ...rest } = {
    academic_year: plan.academic_year,
    course: plan.course,
    load_levels: plan.load_levels,
    items: plan.items.map(({ course_id, title, trimester, credits, is_free_elective }) => ({
      course_id, title, trimester, credits, is_free_elective,
    })),
  };
  if (plan.course !== 4) return { ...rest, load_levels };
  // Прапорець надсилаємо лише коли він увімкнений: стан за замовчуванням не змінює тіло запиту
  return plan.allow_extended_credits ? { ...rest, allow_extended_credits: true } : rest;
}

/**
 * Живі перевірки плану. Результат ключується вмістом плану, тож повільна відповідь на старий стан
 * не перезаписує свіжу. Порожній план бекенд відхиляє (items від 1), тому для нього запиту немає.
 */
export function useValidatePlan(plan: BuilderPlan, options: { debounceMs?: number } = {}) {
  const payload = planPayload(plan);
  const key = JSON.stringify(payload);
  const settled = useDebouncedValue(key, options.debounceMs ?? 400);
  return useQuery({
    queryKey: ["validate", key],
    queryFn: ({ signal }) =>
      request<PlanValidationResponse>("/plans/validate", {
        method: "POST",
        body: payload,
        signal,
      }),
    enabled: payload.items.length > 0 && key === settled,
  });
}

export function usePlan(id: number | null) {
  return useQuery({
    queryKey: ["plan", id],
    queryFn: ({ signal }) => request<PlanResponse>(`/plans/${id}`, { signal }),
    enabled: id !== null,
  });
}

/** Новий план це POST, наявний (є id) це PUT з повною заміною. */
export function useSavePlan() {
  const queryClient = useQueryClient();
  return useMutation<PlanResponse, ApiError, { id: number | null; plan: BuilderPlan; saveDraft?: boolean }>({
    mutationFn: ({ id, plan, saveDraft }) =>
      id === null
        ? request<PlanResponse>("/plans", { method: "POST", body: planPayload(plan) })
        : request<PlanResponse>(`/plans/${id}`, {
            method: "PUT",
            body: planPayload(plan),
            query: { save_draft: saveDraft },
          }),
    onSuccess: (saved) => {
      queryClient.setQueryData(["plan", saved.id], saved);
      void queryClient.invalidateQueries({ queryKey: ["plans"] });
    },
  });
}

// Використання ШІ: Codex застосував спільне оновлення кешу після вибору та повернення плану (#356). Перевірка: Vitest.
function usePlanStatusChange(action: "submit" | "withdraw") {
  const queryClient = useQueryClient();
  return useMutation<PlanResponse, ApiError, number>({
    mutationFn: (id) => request<PlanResponse>(`/plans/${id}/${action}`, { method: "POST" }),
    onSuccess: async (plan) => {
      queryClient.setQueryData(["plan", plan.id], plan);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["plans"] }),
        queryClient.invalidateQueries({ queryKey: ME_KEY }),
        queryClient.invalidateQueries({ queryKey: ["validate"], refetchType: "none" }),
      ]);
    },
  });
}

export function useSubmitPlan() {
  return usePlanStatusChange("submit");
}

export function useWithdrawPlan() {
  return usePlanStatusChange("withdraw");
}
