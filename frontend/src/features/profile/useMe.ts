// Використання ШІ: Codex виправив #220; перевірка: Vitest та TypeScript.
// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: onboarding.test.tsx.
// Codex узгодив дії з доступністю конструктора. Перевірка — фронтенд-тести.
// Додано useSpecialties для довідника програм із САЗ (Antigravity, Gemini 4 Hydrogen). Перевірка: Vitest.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { request } from "../../api/client";
import type { ApiError } from "../../api/errors";
import type { AcademicYear, Me } from "../../api/types";
import { useSession } from "../../auth/session";

export const ME_KEY = ["me"] as const;
// Використання ШІ: Codex узгодив оновлення кешу історії після зміни PDF. Перевірка: Vitest.
export const ACADEMIC_HISTORY_KEY = ["academic-history"] as const;
export const PLAN_PROFILE_REQUIRED =
  "Для створення плану потрібні курс і спеціальність у студентському профілі.";
export const FIRST_YEAR_PLAN_NOTICE =
  "Для 1 курсу план формує деканат, тож у застосунку його не створити.";

export function useMe() {
  const authenticated = useSession((s) => s.status === "authenticated");
  return useQuery({
    queryKey: ME_KEY,
    queryFn: ({ signal }) => request<Me>("/me", { signal }),
    enabled: authenticated,
  });
}

export interface OnboardingInput {
  course_year: 1 | 2 | 3 | 4;
  specialty: string;
}

export function useOnboard() {
  const queryClient = useQueryClient();
  return useMutation<Me, ApiError, OnboardingInput>({
    mutationFn: (input) => request<Me>("/me/onboarding", { method: "POST", body: input }),
    onSuccess: (me) => queryClient.setQueryData(ME_KEY, me),
  });
}

export function useAcademicHistory() {
  const authenticated = useSession((s) => s.status === "authenticated");
  return useQuery({
    queryKey: ACADEMIC_HISTORY_KEY,
    queryFn: ({ signal }) => request<{ years: AcademicYear[] }>("/me/academic-history", { signal }),
    enabled: authenticated,
  });
}

export function useSpecialties() {
  return useQuery({
    queryKey: ["specialties"],
    queryFn: ({ signal }) => request<{ specialties: string[] }>("/specialties", { signal }),
  });
}
