// Використання ШІ: Codex додав відновлення задачі за студентом і роком; перевірка: Vitest.
// Використання ШІ: Codex підключив запуск і опитування API. Перевірка: Vitest і Chromium.
// Codex розрізнив загальний і добовий ліміти. Перевірка: generationLimit.test.ts.
// Використання ШІ: Antigravity (Gemini 4 Hydrogen) додав форматування Retry-After (#298). Перевірка: Vitest.
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { request } from "../../api/client";
import { ApiError, formatRetryAfter } from "../../api/errors";
import type { PlanGeneration, Preferences } from "../../api/types";

export function usePlanGeneration(scope: string, enabled: boolean) {
  const client = useQueryClient();
  const key = `ai-generation:${scope}`;
  const readId = () => {
    try {
      const id = Number(sessionStorage.getItem(key));
      return Number.isSafeInteger(id) && id > 0 ? id : null;
    } catch {
      return null;
    }
  };
  const [stored, setStored] = useState<{ key: string; id: number | null }>(() => ({ key, id: readId() }));
  const id = stored.key === key ? stored.id : readId();
  const [visible, setVisible] = useState(() => document.visibilityState === "visible");
  useEffect(() => {
    const update = () => setVisible(document.visibilityState === "visible");
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, []);
  const start = useMutation({
    onSuccess: (data, variables) => {
      const storageKey = `ai-generation:${variables.scope}`;
      try { sessionStorage.setItem(storageKey, String(data.id)); } catch { /* storage is optional */ }
      setStored({ key: storageKey, id: data.id });
    },
    retry: false,
    mutationFn: ({ preferences }: { scope: string; preferences: Preferences }) => {
      const {
        academic_year, load_levels, direction_ids, include_free_electives,
        preferred_instructor_ids, unwanted_instructor_ids, wants_certificate, certificate_program_id,
      } = preferences;
      return request<PlanGeneration>("/plan-generations", {
        method: "POST",
        body: {
          academic_year, load_levels, direction_ids, include_free_electives,
          preferred_instructor_ids, unwanted_instructor_ids, wants_certificate, certificate_program_id,
        },
      });
    },
  });
  const initial = enabled && start.variables?.scope === scope && start.data?.id === id ? start.data : undefined;
  const status = useQuery({
    queryKey: ["plan-generation", scope, id],
    queryFn: ({ signal }) => request<PlanGeneration>(`/plan-generations/${id}`, { signal }),
    enabled: enabled && visible && id !== null,
    initialData: initial,
    staleTime: Infinity,
    retry: false,
    refetchOnReconnect: false,
    refetchOnWindowFocus: false,
    refetchInterval: ({ state }) =>
      state.data?.status === "pending" && !state.error && visible ? 3000 : false,
    refetchIntervalInBackground: false,
  });
  const generation = enabled ? status.data : undefined;

  function launch(preferences: Preferences) {
    if (start.isPending || generation?.status === "pending") return;
    start.mutate({ scope, preferences });
  }

  function openDraft(onOpen: (id: number) => void) {
    if (!generation?.plan_id) return;
    void client.invalidateQueries({ queryKey: ["plans"] });
    onOpen(generation.plan_id);
  }

  return {
    generation,
    launch,
    openDraft,
    starting: start.isPending,
    startError: start.variables?.scope === scope ? start.error : null,
    statusError: id !== null ? status.error : null,
    checking: status.isFetching,
    checkStatus: status.refetch,
  };
}

export function generationStartError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return "Генерація вже триває. Спробуйте пізніше.";
    if (error.status === 503 && error.code === "AI_DISABLED") return "AI-генерація зараз недоступна.";
    if (error.status === 429) {
      const wait = formatRetryAfter(error.retryAfter);
      const daily = error.details.some(({ field, message }) => field === "rate_limit" && message === "ai_daily");
      if (!daily) {
        return wait ? `Забагато запитів. Спробуйте ${wait}.` : "Забагато запитів. Спробуйте пізніше.";
      }
      return wait
        ? `Вичерпано добовий ліміт генерацій. Спробуйте ${wait}.`
        : "Вичерпано добовий ліміт генерацій. Спробуйте завтра.";
    }
    if (error.status === 422) return "Перевірте побажання на обраний навчальний рік.";
  }
  return "Не вдалося запустити генерацію. Спробуйте ще раз.";
}
