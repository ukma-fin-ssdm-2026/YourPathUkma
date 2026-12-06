// Використання ШІ: файл створено за допомогою Claude (Anthropic), додано кнопку деталей і стриманий hover за допомогою Antigravity (Google DeepMind). Перевірка: catalog-ui.test.tsx.
// Codex уточнив конфігурацію відгуків. Перевірка — фронтенд-тести.
import type { CSSProperties } from "react";
import { ExternalLink } from "lucide-react";
import { Link } from "react-router";
import type { Discipline } from "../../api/types";
import { creditsWord, formatCredits } from "../../lib/credits";
import { trimesterLabel, type Trimester } from "../../lib/trimester";
import { Card } from "../../ui/Card";
import { CreditCategoryBadge } from "../../ui/CreditCategoryBadge";

const tagClass = "rounded-full px-2 py-px text-[11px] ring-1 ring-inset";

export function DisciplineCard({
  discipline,
  reviewsUrl,
  index = 0,
  onInspect,
}: {
  discipline: Discipline;
  reviewsUrl?: string | null;
  index?: number;
  onInspect?: (discipline: Discipline) => void;
}) {
  const directions = discipline.directions ?? [];
  const trimester = trimesterLabel(discipline.trimester as Trimester);
  return (
    <Card
      className="rise flex flex-col gap-2 transition-colors duration-150 ease-out hover:border-cobalt/50"
      style={{ "--i": Math.min(index, 8) } as CSSProperties}
    >
      <div className="flex flex-wrap gap-1.5">
        {/* Використання ШІ: Codex узгодив позначку із серверною категорією (#289). Перевірка: Vitest. */}
        <CreditCategoryBadge category={discipline.credit_category} />
        {directions.slice(0, 3).map((direction) => (
          <span key={direction} className={`${tagClass} text-cobalt ring-cobalt`}>{direction}</span>
        ))}
      </div>
      <h2 className="break-words font-display text-[15px] leading-snug">{discipline.title}</h2>
      <p className="break-words text-[13px] text-ink-2">
        {discipline.instructor} · {discipline.recommended_year} курс ·{" "}
        {discipline.offerings?.length === 0 ? "Семестри потребують уточнення" : trimester}
      </p>
      {discipline.faculty && <p className="text-[13px] text-ink-2">{discipline.faculty}</p>}
      {discipline.offerings && discipline.offerings.length > 1 && (
        <p className="break-words text-[13px] text-ink-2">
          {discipline.semester_mode === "continuation" ? "Обов’язкове продовження" : "Варіанти"}:{" "}
          {discipline.offerings
            .map(
              (o) =>
                `${trimesterLabel(o.trimester as Trimester)} — ${formatCredits(o.credits)} кр.`,
            )
            .join(", ")}
        </p>
      )}
      {(discipline.certificate_programs ?? []).length > 0 && (
        <p className="break-words text-[13px] text-ink-2">
          Входить у сертифікат:{" "}
          {discipline.certificate_programs!.map((title, position) => (
            <span key={title}>
              {position > 0 && ", "}
              <Link to="/certificates" className="text-cobalt underline">
                {title}
              </Link>
            </span>
          ))}
        </p>
      )}
      {discipline.description && (
        <p className="line-clamp-2 break-words text-sm text-ink-2">{discipline.description}</p>
      )}
      <div className="mt-auto flex items-center justify-between gap-2 pt-1">
        <span className="font-display text-xl tabular-nums">
          {discipline.offerings && discipline.offerings.length !== 1 ? null : (
            <>
              <b className="font-medium">{formatCredits(discipline.credits)}</b>{" "}
              <small className="font-sans text-xs text-ink-2">
                {creditsWord(discipline.credits)}
              </small>
            </>
          )}
        </span>
        <div className="flex items-center gap-1.5">
          {onInspect && (
            <button
              type="button"
              onClick={() => onInspect(discipline)}
              className="cursor-pointer rounded-lg px-2.5 py-1.5 text-[13px] font-semibold text-cobalt transition-colors duration-150 hover:bg-info-bg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
            >
              Детальніше
            </button>
          )}
          {reviewsUrl && (
            <a
              href={reviewsUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 rounded-lg px-3 py-1.5 text-[13px] font-semibold text-ink ring-1 ring-inset ring-rule transition-[transform,background-color] duration-150 ease-out hover:bg-paper active:scale-[.97] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
            >
              Відгуки
              <ExternalLink aria-hidden="true" className="size-3" strokeWidth={1.75} />
            </a>
          )}
        </div>
      </div>
    </Card>
  );
}
