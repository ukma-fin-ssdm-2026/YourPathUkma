// Використання ШІ: файл створено за допомогою Claude Code (Anthropic) для issue #321. Перевірка: certificates.test.tsx.
import { useQuery } from "@tanstack/react-query";
import { request } from "../../api/client";
import type { CertificateProgram, CertificateProgramDetail } from "../../api/types";

/** Студентський список: приховані програми сервер не віддає. */
export function useCertificatePrograms(enabled = true) {
  return useQuery({
    queryKey: ["certificate-programs"],
    queryFn: ({ signal }) => request<CertificateProgram[]>("/certificate-programs", { signal }),
    staleTime: 5 * 60 * 1000,
    enabled,
  });
}

export function useCertificateProgram(id: number) {
  return useQuery({
    queryKey: ["certificate-programs", id],
    queryFn: ({ signal }) =>
      request<CertificateProgramDetail>(`/certificate-programs/${id}`, { signal }),
    enabled: Number.isInteger(id) && id > 0,
  });
}
