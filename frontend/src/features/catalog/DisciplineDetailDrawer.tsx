// Використання ШІ: файл створено за допомогою Antigravity (Google DeepMind). Перевірка: npm run typecheck, lint.
import { useRef } from "react";
import { BookOpen, Clock, ExternalLink, Plus, User, X } from "lucide-react";
import { Link } from "react-router";
import type { Discipline } from "../../api/types";
import { creditsWord, formatCredits } from "../../lib/credits";
import { trimesterLabel, type Trimester } from "../../lib/trimester";
import { Button } from "../../ui/Button";
import { useExitTransition } from "../../ui/motion";
import { useDialogFocus } from "../../ui/useDialogFocus";

export function DisciplineDetailDrawer({
  discipline,
  reviewsUrl,
  onAdd,
  onClose,
}: {
  discipline: Discipline | null;
  reviewsUrl?: string | null;
  onAdd?: (discipline: Discipline) => void;
  onClose: () => void;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const open = discipline !== null;
  useDialogFocus(panelRef, onClose, open);
  const { mounted, closing } = useExitTransition(open, 160);

  if (!mounted || !discipline) return null;

  const directions = discipline.directions ?? [];
  const semesters = discipline.semesters ?? [];
  const offerings = discipline.offerings ?? [];
  const certificates = discipline.certificate_programs ?? [];

  return (
    <div
      className={`dialog-backdrop fixed inset-0 z-40 flex justify-end ${closing ? "is-closing" : ""}`}
    >
      <button
        type="button"
        aria-label="Закрити деталі"
        tabIndex={-1}
        onClick={onClose}
        className="fixed inset-0 cursor-default bg-black/40"
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="drawer-discipline-title"
        className={`drawer-panel relative z-10 flex h-full w-full max-w-md flex-col gap-4 overflow-y-auto border-l border-rule bg-surface p-6 shadow-2xl ${closing ? "is-closing" : ""}`}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex flex-wrap gap-1.5">
            {(discipline.credit_category === "free_choice" || directions.length === 0) && (
              <span className="rounded-full px-2.5 py-0.5 text-xs font-medium text-violet-text ring-1 ring-inset ring-violet">
                вільний вибір
              </span>
            )}
            {directions.map((direction) => (
              <span
                key={direction}
                className="rounded-full px-2.5 py-0.5 text-xs font-medium text-cobalt ring-1 ring-inset ring-cobalt"
              >
                {direction}
              </span>
            ))}
          </div>
          <button
            type="button"
            aria-label="Закрити деталі"
            onClick={onClose}
            className="grid size-8 shrink-0 cursor-pointer place-items-center rounded-lg border border-rule bg-paper text-ink-2 transition-colors hover:text-ink focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <X aria-hidden="true" className="size-4" strokeWidth={1.75} />
          </button>
        </div>

        <h2 id="drawer-discipline-title" className="font-display text-xl leading-snug">
          {discipline.title}
        </h2>

        <div className="grid gap-2 rounded-xl border border-rule bg-paper p-3.5 text-sm">
          <div className="flex items-center gap-2 text-ink">
            <User aria-hidden="true" className="size-4 shrink-0 text-ink-2" strokeWidth={1.75} />
            <span>{discipline.instructor}</span>
          </div>
          <div className="flex items-center gap-2 text-ink-2">
            <BookOpen aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.75} />
            <span>
              {discipline.recommended_year} курс ·{" "}
              {offerings.length === 0
                ? "Семестри потребують уточнення"
                : trimesterLabel(discipline.trimester as Trimester)}{" "}
              ·{" "}
              <b className="font-semibold text-ink">
                {formatCredits(discipline.credits)} {creditsWord(discipline.credits)}
              </b>
            </span>
          </div>
          {discipline.faculty && (
            <div className="text-xs text-ink-2">Факультет: {discipline.faculty}</div>
          )}
        </div>

        {offerings.length > 1 && (
          <div className="grid gap-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-2">
              {discipline.semester_mode === "continuation"
                ? "Обов’язкове продовження"
                : "Варіанти викладання"}
            </h3>
            <ul className="grid gap-1.5">
              {offerings.map((o) => (
                <li
                  key={`${o.trimester}-${o.credits}`}
                  className="flex items-center justify-between rounded-lg border border-rule bg-paper px-3 py-2 text-sm tabular-nums"
                >
                  <span>{trimesterLabel(o.trimester as Trimester)}</span>
                  <span className="text-ink-2">{formatCredits(o.credits)} кр.</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {semesters.length > 0 && (
          <div className="grid gap-2">
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-ink-2">
              <Clock aria-hidden="true" className="size-3.5" strokeWidth={1.75} />
              Навантаження по триместрах (САЗ)
            </h3>
            <ul className="grid gap-1.5">
              {semesters.map((sem, index) => (
                <li
                  key={`${sem.season}-${sem.number ?? index}`}
                  className="flex items-center justify-between rounded-lg border border-rule bg-paper px-3 py-2 text-sm tabular-nums"
                >
                  <span>
                    {sem.season}
                    {sem.number !== null ? ` (${sem.number})` : ""}
                  </span>
                  <span className="text-ink-2">
                    {sem.credits !== null ? `${formatCredits(sem.credits)} кр.` : "— кр."}
                    {sem.weekly_hours !== null && sem.weekly_hours !== undefined
                      ? ` · ${sem.weekly_hours} год/тиждень`
                      : ""}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="grid gap-1.5">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-2">Опис</h3>
          <p className="whitespace-pre-line text-sm leading-relaxed text-ink">
            {discipline.description || "Опис для цієї дисципліни поки відсутній."}
          </p>
        </div>

        {certificates.length > 0 && (
          <div className="grid gap-1.5">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-2">
              Сертифікатні програми
            </h3>
            <div className="flex flex-wrap gap-1.5">
              {certificates.map((cert) => (
                <Link
                  key={cert}
                  to="/certificates"
                  className="rounded-full border border-rule bg-paper px-2.5 py-1 text-xs font-medium text-cobalt hover:border-cobalt"
                >
                  {cert}
                </Link>
              ))}
            </div>
          </div>
        )}

        <div className="mt-auto flex flex-wrap gap-2 border-t border-rule pt-4">
          {onAdd && (
            <Button
              leadingIcon={<Plus className="size-4" strokeWidth={2} />}
              onClick={() => {
                onAdd(discipline);
                onClose();
              }}
            >
              Додати в план
            </Button>
          )}
          {reviewsUrl && (
            <a
              href={reviewsUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-[10px] px-4 py-2.5 text-sm font-semibold text-ink ring-1 ring-inset ring-rule transition-colors hover:bg-paper focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              Відгуки
              <ExternalLink aria-hidden="true" className="size-3.5" strokeWidth={1.75} />
            </a>
          )}
        </div>
      </div>
    </div>
  );
}
