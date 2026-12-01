// Використання ШІ: файл створено за допомогою Claude Code (Anthropic) для issue #321. Перевірка: certificatesAdmin.test.tsx.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { request } from "../../../api/client";
import type { ApiError } from "../../../api/errors";
import type { AdminCertificateProgram } from "../../../api/types";

const KEY = ["admin", "certificate-programs"];

export function useAdminCertificatePrograms() {
  return useQuery({
    queryKey: KEY,
    queryFn: ({ signal }) =>
      request<{ certificate_programs: AdminCertificateProgram[] }>("/admin/certificate-programs", {
        signal,
      }),
  });
}

/** Звірка перераховує доступність, тому оновлюємо й адмінський, і студентський списки. */
function useInvalidate() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: KEY });
    void queryClient.invalidateQueries({ queryKey: ["certificate-programs"] });
  };
}

/** `courseId: null` скасовує звірку. */
export function useMatchEntry() {
  const invalidate = useInvalidate();
  return useMutation<
    unknown,
    ApiError,
    { programId: number; entryId: number; courseId: number | null }
  >({
    mutationFn: ({ programId, entryId, courseId }) =>
      request(`/admin/certificate-programs/${programId}/courses/${entryId}`, {
        method: "PUT",
        body: { course_id: courseId },
      }),
    onSuccess: invalidate,
  });
}

export function useSetHidden() {
  const invalidate = useInvalidate();
  return useMutation<unknown, ApiError, { programId: number; hidden: boolean }>({
    mutationFn: ({ programId, hidden }) =>
      request(`/admin/certificate-programs/${programId}`, { method: "PATCH", body: { hidden } }),
    onSuccess: invalidate,
  });
}
