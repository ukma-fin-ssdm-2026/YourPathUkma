// Використання ШІ: файл створено за допомогою Claude Code (Anthropic) для issue #321. Перевірка: certificatesAdmin.test.tsx.
import { toast } from "sonner";
import type { AdminCertificateEntry, AdminCertificateProgram } from "../../../api/types";
import { Badge } from "../../../ui/Badge";
import { Button } from "../../../ui/Button";
import { Card } from "../../../ui/Card";
import { useAdminCertificatePrograms, useMatchEntry, useSetHidden } from "./useCertificatesAdmin";

const STATUS: Record<AdminCertificateEntry["match_status"], string> = {
  matched: "Звірено",
  ambiguous: "Потрібне рішення",
  not_found: "Немає в каталозі",
};

function Entry({
  program,
  entry,
}: {
  program: AdminCertificateProgram;
  entry: AdminCertificateEntry;
}) {
  const match = useMatchEntry();
  const candidates = entry.candidates ?? [];
  const apply = (courseId: number | null) =>
    match.mutate(
      { programId: program.id, entryId: entry.id, courseId },
      {
        onSuccess: () => toast.success(courseId === null ? "Звірку скасовано" : "Звірку збережено"),
      },
    );
  return (
    <li className="grid gap-2 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="break-words font-medium">{entry.raw_title}</span>
        <Badge tone={entry.match_status === "matched" ? "ok" : "warn"}>
          {STATUS[entry.match_status]}
        </Badge>
      </div>
      {entry.match_status === "matched" && (
        <div className="flex flex-wrap items-center gap-3 text-sm text-ink-2">
          <span>Каталог: {entry.course_title ?? `#${entry.course_id}`}</span>
          <Button
            variant="ghost"
            size="sm"
            disabled={match.isPending}
            onClick={() => apply(null)}
            aria-label={`Скасувати звірку: ${entry.raw_title}`}
          >
            Скасувати звірку
          </Button>
        </div>
      )}
      {entry.match_status !== "matched" && candidates.length > 0 && (
        <ul className="grid gap-1.5" aria-label={`Кандидати для ${entry.raw_title}`}>
          {candidates.map((candidate) => (
            <li key={candidate.id} className="flex flex-wrap items-center gap-3 text-sm">
              <span className="break-words">{candidate.title}</span>
              <Button
                variant="ghost"
                size="sm"
                disabled={match.isPending}
                onClick={() => apply(candidate.id)}
                aria-label={`Звірити «${entry.raw_title}» з «${candidate.title}»`}
              >
                Звірити
              </Button>
            </li>
          ))}
        </ul>
      )}
      {match.isError && (
        <p role="alert" className="text-sm text-bad">
          {match.error.message}
        </p>
      )}
      {entry.match_status === "not_found" && (
        <p className="text-sm text-ink-2">Схожих дисциплін у каталозі немає.</p>
      )}
    </li>
  );
}

function Program({ program }: { program: AdminCertificateProgram }) {
  const setHidden = useSetHidden();
  return (
    <Card className="grid gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="break-words font-display text-base">{program.title}</h2>
        <Badge tone={program.availability === "AVAILABLE" ? "ok" : "warn"}>
          {program.availability === "AVAILABLE" ? "Доступна" : "Недоступна"}
        </Badge>
        {program.hidden && <Badge tone="neutral">Прихована</Badge>}
        <Button
          variant="ghost"
          size="sm"
          className="ml-auto"
          disabled={setHidden.isPending}
          onClick={() =>
            setHidden.mutate(
              { programId: program.id, hidden: !program.hidden },
              { onError: (error) => toast.error(error.message) },
            )
          }
        >
          {program.hidden ? "Показати студентам" : "Приховати від студентів"}
        </Button>
      </div>
      <p className="text-sm text-ink-2">
        Дисциплін: {program.course_count}, не звірено: {program.unmatched_count}
      </p>
      <ul className="divide-y divide-rule">
        {program.courses.map((entry) => (
          <Entry key={entry.id} program={program} entry={entry} />
        ))}
      </ul>
    </Card>
  );
}

export function CertificatesAdminPage() {
  const programs = useAdminCertificatePrograms();
  return (
    <section aria-label="Сертифікати" className="grid gap-4">
      <h1 className="font-display text-[22px]">Сертифікати</h1>
      <p className="text-ink-2">
        Програма недоступна, доки хоча б одна її дисципліна не звірена з опублікованим каталогом.
      </p>
      {programs.isError && (
        <p role="alert" className="text-bad">
          Не вдалося завантажити програми. Оновіть сторінку.
        </p>
      )}
      {programs.isPending && (
        <p role="status" className="text-ink-2">
          Завантаження…
        </p>
      )}
      {programs.data?.certificate_programs.length === 0 && (
        <p role="status" className="text-ink-2">
          Сертифікатних програм ще немає. Запустіть синхронізацію сертифікатів.
        </p>
      )}
      {programs.data?.certificate_programs.map((program) => (
        <Program key={program.id} program={program} />
      ))}
    </section>
  );
}
