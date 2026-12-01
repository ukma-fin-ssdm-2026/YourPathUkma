// Використання ШІ: файл створено за допомогою Claude Code (Anthropic) для issue #321. Перевірка: certificates.test.tsx.
import { Link, useParams } from "react-router";
import { ApiError } from "../../api/errors";
import { useConfig } from "../../api/config";
import { Card } from "../../ui/Card";
import { linkGhostClass } from "../../ui/linkButton";
import { useDirections } from "../catalog/useDisciplines";
import { AvailabilityBadge, directionNames } from "./CertificatesPage";
import { useCertificateProgram } from "./useCertificates";

export function CertificateDetailPage() {
  const id = Number(useParams().id);
  const config = useConfig();
  const enabled = config.data?.features.certificate_programs === true;
  const program = useCertificateProgram(enabled ? id : 0);
  const directions = useDirections();
  const back = (
    <Link to="/certificates" className={`${linkGhostClass} self-start`}>
      ← Усі програми
    </Link>
  );

  if (config.isPending) {
    return (
      <p role="status" className="text-ink-2">
        Завантаження…
      </p>
    );
  }
  if (!enabled) {
    return (
      <section className="grid gap-3">
        <p role="status" className="text-ink-2">
          Сертифікатні програми поки що не ввімкнено.
        </p>
        {back}
      </section>
    );
  }
  if (program.isError) {
    const notFound = program.error instanceof ApiError && program.error.status === 404;
    return (
      <section className="grid gap-3">
        <p role="alert" className="text-bad">
          {notFound ? "Програму не знайдено." : "Не вдалося завантажити програму. Оновіть сторінку."}
        </p>
        {back}
      </section>
    );
  }
  if (!program.data) {
    return (
      <p role="status" className="text-ink-2">
        Завантаження…
      </p>
    );
  }

  const data = program.data;
  const missing = data.courses.filter((course) => course.match_status === "not_found");
  const names = directionNames(data.direction_ids, directions.data?.directions ?? []);
  return (
    <section aria-label={data.title} className="grid gap-4">
      {back}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="break-words font-display text-[22px]">{data.title}</h1>
        <AvailabilityBadge availability={data.availability} />
      </div>
      {names.length > 0 && <p className="text-ink-2">Напрямки: {names.join(", ")}</p>}
      {data.availability === "UNAVAILABLE" && (
        <p role="status" className="rounded-[10px] bg-warn-bg px-4 py-3 text-warn">
          {missing.length > 0
            ? `Недоступна цього року: у каталозі САЗ немає ${missing.length} дисциплін.`
            : "Недоступна цього року: програма не має підтверджених дисциплін."}
        </p>
      )}
      <Card>
        <h2 className="font-display text-base">Дисципліни програми</h2>
        {data.courses.length === 0 ? (
          <p className="mt-2 text-ink-2">Склад програми ще не завантажено.</p>
        ) : (
          <ul className="mt-3 divide-y divide-rule">
            {data.courses.map((course) => (
              <li
                key={`${course.raw_title}:${course.course_id ?? "none"}`}
                className="flex flex-wrap items-center justify-between gap-2 py-2"
              >
                <span className="break-words">{course.raw_title}</span>
                <span
                  className={
                    course.match_status === "matched" ? "text-sm text-ok" : "text-sm text-warn"
                  }
                >
                  {course.match_status === "matched" ? "Є в каталозі" : "Немає в каталозі цього року"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {/^https?:\/\//i.test(data.source_url) && (
        <a
          href={data.source_url}
          target="_blank"
          rel="noopener noreferrer"
          className={`${linkGhostClass} self-start`}
        >
          Сторінка програми ↗
        </a>
      )}
    </section>
  );
}
