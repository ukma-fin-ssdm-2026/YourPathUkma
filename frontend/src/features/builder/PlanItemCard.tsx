// Використання ШІ: файл створено за допомогою Claude (Anthropic), додано плавні акордеони та іконки за допомогою Antigravity (Google DeepMind). Перевірка: columns.test.tsx.
// Codex додав пояснення та альтернативи ШІ. Перевірка: тести конструктора.
import { useEffect, useRef, useState } from "react";
import { ArrowLeftRight, ChevronDown, Sparkles, X } from "lucide-react";
import type { PlanAlternative, PlanItem } from "../../api/types";
import { formatCredits } from "../../lib/credits";
import { CreditCategoryBadge } from "../../ui/CreditCategoryBadge";
import { canAnimate } from "../../ui/motion";

export function PlanItemCard({
  item,
  error,
  onRemove,
  onAlternative,
}: {
  item: PlanItem;
  error?: string;
  onRemove: (courseId: number) => void;
  onAlternative?: (courseId: number, alternative: PlanAlternative) => void;
}) {
  const [leaving, setLeaving] = useState(false);
  const [whyOpen, setWhyOpen] = useState(false);
  const [altOpen, setAltOpen] = useState(false);
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  /** Спершу відлітає картка, і лише потім дисципліна прибирається з плану. */
  function handleRemove() {
    if (leaving) return;
    if (!canAnimate()) return onRemove(item.course_id);
    setLeaving(true);
    timer.current = window.setTimeout(() => onRemove(item.course_id), 180);
  }

  return (
    <div
      data-testid={`item-${item.course_id}`}
      className={
        (leaving ? "leave-out " : "") +
        "pop-in grid gap-1 rounded-[10px] border border-transparent bg-paper px-3 py-2.5 transition-[translate,border-color] duration-200 ease-out hover:-translate-y-0.5 hover:border-rule " +
        (item.is_free_elective ? "shadow-[inset_3px_0_0_var(--violet)]" : "")
      }
    >
      <div className="flex items-start justify-between gap-2">
        <span className="break-words font-medium">{item.title}</span>
        <b className="font-display text-sm tabular-nums">
          {item.credits_complete === false ? "Кредити невідомі" : formatCredits(item.credits)}
        </b>
      </div>
      <div className="flex items-center justify-between gap-2 text-xs">
        {/* Використання ШІ: Codex показав категорію вибіркового елемента плану (#289). Перевірка: Vitest. */}
        <CreditCategoryBadge category={item.is_free_elective ? "free_choice" : "professional"} />
        <button
          type="button"
          aria-label={`Прибрати ${item.title}`}
          onClick={handleRemove}
          className="inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-0.5 text-ink-2 transition-colors duration-150 ease-out hover:bg-surface hover:text-bad active:scale-[.97] focus-visible:outline-2 focus-visible:outline-cobalt"
        >
          <X aria-hidden="true" className="size-3" strokeWidth={2} />
          Прибрати
        </button>
      </div>
      {error && (
        <p role="alert" className="text-xs text-bad">
          {error}
        </p>
      )}
      {item.ai_explanation && (
        <div className="accordion-item border-t border-rule pt-2 text-xs" data-open={whyOpen}>
          <button
            type="button"
            aria-expanded={whyOpen}
            onClick={() => setWhyOpen((open) => !open)}
            className="flex w-full cursor-pointer items-center justify-between gap-1.5 font-semibold text-cobalt-d focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <span className="inline-flex items-center gap-1.5">
              <Sparkles aria-hidden="true" className="size-3.5 shrink-0" strokeWidth={1.75} />
              Чому запропоновано
            </span>
            <ChevronDown
              aria-hidden="true"
              className={`size-3.5 shrink-0 transition-transform duration-200 ${whyOpen ? "rotate-180" : ""}`}
            />
          </button>
          <div className="accordion-content">
            <div className="accordion-inner">
              <p className="mt-1.5 wrap-break-word text-ink-2">{item.ai_explanation}</p>
            </div>
          </div>
        </div>
      )}
      {!!item.alternatives?.length && onAlternative && (
        <div className="accordion-item border-t border-rule pt-2 text-xs" data-open={altOpen}>
          <button
            type="button"
            aria-expanded={altOpen}
            onClick={() => setAltOpen((open) => !open)}
            className="flex w-full cursor-pointer items-center justify-between gap-1.5 font-semibold text-cobalt-d focus-visible:outline-2 focus-visible:outline-cobalt"
          >
            <span className="inline-flex items-center gap-1.5">
              <ArrowLeftRight aria-hidden="true" className="size-3.5 shrink-0" strokeWidth={1.75} />
              Альтернативи
            </span>
            <ChevronDown
              aria-hidden="true"
              className={`size-3.5 shrink-0 transition-transform duration-200 ${altOpen ? "rotate-180" : ""}`}
            />
          </button>
          <div className="accordion-content">
            <div className="accordion-inner">
              <ul className="mt-1.5 grid gap-2">
                {item.alternatives.map((alternative) => (
                  <li key={alternative.course_id} className="grid gap-1">
                    <span className="wrap-break-word">
                      {alternative.title} ·{" "}
                      {alternative.credits_complete === false
                        ? "кредити невідомі"
                        : `${formatCredits(alternative.credits)} кр.`}
                    </span>
                    <button
                      type="button"
                      disabled={alternative.credits_complete === false}
                      className="cursor-pointer justify-self-start rounded-md px-1 py-1 font-medium text-cobalt-d hover:underline disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2"
                      aria-label={`Замінити на ${alternative.title}`}
                      onClick={() => onAlternative(item.course_id, alternative)}
                    >
                      Вибрати
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
