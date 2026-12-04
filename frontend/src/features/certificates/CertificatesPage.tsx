// Використання ШІ: файл створено за допомогою Claude Code (Anthropic) для issue #321. Перевірка: certificates.test.tsx.
import type { CSSProperties } from "react";
import { Link } from "react-router";
import { useConfig } from "../../api/config";
import type { CertificateProgram, Direction } from "../../api/types";
import { Badge } from "../../ui/Badge";
import { Card } from "../../ui/Card";
import { CardsSkeleton } from "../../ui/Skeleton";
import { linkGhostClass } from "../../ui/linkButton";
import { useDirections } from "../catalog/useDisciplines";
import { useCertificatePrograms } from "./useCertificates";

export function directionNames(ids: number[], directions: Direction[]): string[] {
  const byId = new Map(directions.map((direction) => [direction.id, direction.name]));
  return ids.flatMap((id) => (byId.has(id) ? [byId.get(id)!] : []));
}

export function AvailabilityBadge({ availability }: { availability: CertificateProgram["availability"] }) {
  return availability === "AVAILABLE" ? (
    <Badge tone="ok">Доступна цього року</Badge>
  ) : (
    <Badge tone="warn">Недоступна цього року</Badge>
  );
}

export function CertificatesPage() {
  const config = useConfig();
  const enabled = config.data?.features.certificate_programs === true;
  const programs = useCertificatePrograms(enabled);
  const directions = useDirections();

  if (config.isPending) {
    return (
      <p role="status" className="text-ink-2">
        Завантаження…
      </p>
    );
  }
  if (!enabled) {
    return (
      <section aria-label="Сертифікатні програми" className="grid gap-2">
        <h1 className="font-display text-[22px]">Сертифікатні програми</h1>
        <p role="status" className="text-ink-2">
          Сертифікатні програми поки що не ввімкнено.
        </p>
      </section>
    );
  }

  return (
    <section aria-label="Сертифікатні програми" className="grid gap-4">
      <h1 className="font-display text-[22px]">Сертифікатні програми</h1>
      <p className="text-ink-2">
        Програма доступна, лише якщо всі її дисципліни є в каталозі САЗ цього року.
      </p>
      {programs.isError && (
        <p role="alert" className="text-bad">
          Не вдалося завантажити програми. Оновіть сторінку.
        </p>
      )}
      {programs.isPending && <CardsSkeleton count={4} />}
      {programs.data?.length === 0 && (
        <p role="status" className="text-ink-2">
          Сертифікатних програм поки немає.
        </p>
      )}
      <ul className="grid gap-3 sm:grid-cols-2">
        {programs.data?.map((program, index) => {
          const names = directionNames(program.direction_ids, directions.data?.directions ?? []);
          return (
            <li key={program.id}>
              <Card
                className="rise flex h-full flex-col gap-2 transition-colors duration-150 hover:border-cobalt/50"
                style={{ "--i": Math.min(index, 8) } as CSSProperties}
              >
                <div>
                  <AvailabilityBadge availability={program.availability} />
                </div>
                <h2 className="break-words font-display text-[15px] leading-snug">
                  {program.title}
                </h2>
                <p className="text-[13px] text-ink-2">
                  Дисциплін: {program.course_count}
                  {names.length > 0 && ` · ${names.join(", ")}`}
                </p>
                <Link
                  to={`/certificates/${program.id}`}
                  className={`${linkGhostClass} mt-auto self-start`}
                  aria-label={`Деталі програми ${program.title}`}
                >
                  Деталі
                </Link>
              </Card>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
