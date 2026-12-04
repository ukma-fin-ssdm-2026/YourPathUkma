// Використання ШІ: файл створено за допомогою Claude (Anthropic), додано скелетон і картки швидкого доступу за допомогою Antigravity (Google DeepMind). Перевірка: profile.test.tsx.
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
import type { CSSProperties } from "react";
import { ArrowRight, Award, BookOpen, Compass, Plus } from "lucide-react";
import { Link } from "react-router";
import { useConfig } from "../../api/config";
import { defaultPlanYear } from "../../lib/planParams";
import { Button } from "../../ui/Button";
import { Card } from "../../ui/Card";
import { ProfileSkeleton } from "../../ui/Skeleton";
import { linkButtonClass } from "../../ui/linkButton";
import { useDeaneryDocuments } from "../deanery/useDeanery";
import { formatCredits } from "../../lib/credits";
import { CreditsLedger } from "./CreditsLedger";
import { LimitsStrip } from "./LimitsStrip";
import { useAcademicHistory, useMe } from "./useMe";

export { defaultPlanYear } from "../../lib/planParams";

export function ProfilePage() {
  const me = useMe();
  const history = useAcademicHistory();
  const config = useConfig();
  const student = me.data?.student;

  if (me.isError) {
    return (
      <p role="alert" className="text-bad">
        Не вдалося завантажити профіль. Оновіть сторінку.
      </p>
    );
  }
  if (!me.data) {
    return <ProfileSkeleton />;
  }
  if (!student) {
    return (
      <p className="text-ink-2">
        Для облікового запису адміністратора профіль студента не потрібен.
      </p>
    );
  }

  const limits = config.data?.limits;
  const year = defaultPlanYear(
    new Date(),
    limits?.academic_year_min ?? 2024,
    limits?.academic_year_max ?? 2030,
  );

  return (
    <div className="grid gap-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-[28px] leading-tight">
            Ваш шлях до {student.credits.total_limit} кредитів
          </h1>
          <p className="mt-1.5 text-ink-2">
            {student.course_year} курс · {student.specialty}
          </p>
        </div>
        <div className="grid justify-items-end gap-1">
          {student.can_create_plan ? (
            <Link
              to="/path/create"
              className={`${linkButtonClass} inline-flex items-center gap-1.5`}
            >
              <Plus aria-hidden="true" className="size-4" strokeWidth={2} />
              Створити план на {year}
            </Link>
          ) : (
            <>
              <Button disabled>Створити план на {year}</Button>
              {student.course_year === 1 && (
                <small className="text-sm text-ink-2">Для 1 курсу план формує деканат.</small>
              )}
            </>
          )}
        </div>
      </div>

      <Card className="rise p-7" style={{ "--i": 1 } as CSSProperties}>
        <div className="mb-5 flex flex-wrap items-baseline justify-between gap-3">
          <h2 className="font-display text-base">Кредити за чотири роки</h2>
        </div>
        <LimitsStrip credits={student.credits} />
        <div className="mt-7">
          {history.isPending ? (
            <div
              role="status"
              aria-label="Завантажуємо журнал кредитів"
              className="h-40 shimmer rounded-xl bg-rule"
            />
          ) : history.isError ? (
            <p role="alert" className="text-bad">
              Не вдалося завантажити історію навчання.
            </p>
          ) : (
            <CreditsLedger years={history.data.years} />
          )}
        </div>
      </Card>

      <div className="rise grid gap-3 sm:grid-cols-3" style={{ "--i": 2 } as CSSProperties}>
        <Link
          to="/path/plan"
          className="group flex items-center justify-between gap-3 rounded-2xl border border-rule bg-surface p-4 transition-colors duration-150 hover:border-cobalt/50 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <div className="flex items-center gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-info-bg text-cobalt">
              <Compass aria-hidden="true" className="size-4" strokeWidth={1.75} />
            </span>
            <div>
              <b className="block text-sm font-semibold">Мої плани</b>
              <small className="text-xs text-ink-2">Перегляд та історія</small>
            </div>
          </div>
          <ArrowRight
            aria-hidden="true"
            className="size-4 text-ink-2 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-cobalt"
          />
        </Link>

        <Link
          to="/catalog"
          className="group flex items-center justify-between gap-3 rounded-2xl border border-rule bg-surface p-4 transition-colors duration-150 hover:border-cobalt/50 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <div className="flex items-center gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-info-bg text-cobalt">
              <BookOpen aria-hidden="true" className="size-4" strokeWidth={1.75} />
            </span>
            <div>
              <b className="block text-sm font-semibold">Каталог дисциплін</b>
              <small className="text-xs text-ink-2">Пошук за напрямками</small>
            </div>
          </div>
          <ArrowRight
            aria-hidden="true"
            className="size-4 text-ink-2 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-cobalt"
          />
        </Link>

        <Link
          to="/certificates"
          className="group flex items-center justify-between gap-3 rounded-2xl border border-rule bg-surface p-4 transition-colors duration-150 hover:border-cobalt/50 focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <div className="flex items-center gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-info-bg text-cobalt">
              <Award aria-hidden="true" className="size-4" strokeWidth={1.75} />
            </span>
            <div>
              <b className="block text-sm font-semibold">Сертифікати</b>
              <small className="text-xs text-ink-2">Перевірка доступності</small>
            </div>
          </div>
          <ArrowRight
            aria-hidden="true"
            className="size-4 text-ink-2 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-cobalt"
          />
        </Link>
      </div>

      <DocumentCourses />
    </div>
  );
}

function DocumentCourses() {
  const documents = useDeaneryDocuments();
  const groups = (documents.data?.deanery_documents ?? [])
    .map((doc) => ({
      ...doc,
      matched: (doc.parse_rows ?? []).filter((row) => row.course_id != null && !row.error),
    }))
    .filter((doc) => doc.matched.length > 0);
  if (!groups.length) return null;
  return (
    <Card className="grid gap-4 p-7">
      <h2 className="font-display text-base">З документа деканату</h2>
      <p className="text-sm text-ink-2">Зіставлені дисципліни та кредити з навчального плану.</p>
      {groups.map((doc) => (
        <section key={doc.id} className="grid gap-2">
          <h3 className="font-semibold">{doc.academic_year}/{doc.academic_year + 1}</h3>
          <ul className="divide-y divide-rule">
            {doc.matched.map((row) => (
              <li key={`${row.course_id}-${row.trimester}`} className="flex justify-between gap-3 py-2 text-sm">
                <span>{row.raw_title} · Триместр {row.trimester}</span>
                <span className="whitespace-nowrap">{formatCredits(row.credits ?? 0)} ЄКТС</span>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Card>
  );
}
