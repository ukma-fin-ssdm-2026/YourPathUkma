// Використання ШІ: Codex додав безпечні повідомлення помилок; перевірка: Vitest.
// Використання ШІ: Codex додав пояснення помилок відбору; перевірка: Vitest і TypeScript.
// Використання ШІ: Codex створив блок стану генерації, оновлено поетапний прогрес за допомогою Antigravity (Google DeepMind). Перевірка: Vitest і Chromium.
import { useEffect, useState } from "react";
import { CheckCircle2, Sparkles } from "lucide-react";
import { formatCredits } from "../../lib/credits";
import { Button } from "../../ui/Button";
import { usePlan } from "./useBuilderData";
import { generationStartError, type usePlanGeneration } from "./usePlanGeneration";

const AI_STAGES = [
  "Аналізуємо ваші напрямки та історію…",
  "Підбираємо дисципліни за триместрами…",
  "Формуємо резервні альтернативи…",
];

export function GenerationPanel({
  task,
  onOpen,
}: {
  task: ReturnType<typeof usePlanGeneration>;
  onOpen: (id: number) => void;
}) {
  const { generation, startError, statusError, starting, checking, checkStatus, openDraft } = task;
  const planId = generation?.status === "succeeded" ? generation.plan_id ?? null : null;
  const ready = planId !== null;
  const result = usePlan(planId);
  const [stage, setStage] = useState(0);

  const pending = (starting || generation?.status === "pending") && !ready && !startError;
  useEffect(() => {
    if (!pending) return;
    const id = window.setInterval(() => {
      setStage((s) => (s + 1) % AI_STAGES.length);
    }, 3200);
    return () => window.clearInterval(id);
  }, [pending]);
  const displayStage = pending ? stage : 0;

  if (!starting && !generation && !startError) return null;

  const failed = generation?.status === "failed" || (generation?.status === "succeeded" && !ready);
  const error = startError
    ? generationStartError(startError)
    : statusError
      ? "Не вдалося перевірити стан генерації."
      : failed
        ? generationFailureMessage(generation?.error, generation?.error_code)
        : null;
  const heading = error ?? (ready ? "План із ШІ готовий" : "Генеруємо план…");
  return (
    <section
      key={heading}
      aria-label="Генерація плану з ШІ"
      className="rounded-2xl border border-rule bg-info-bg p-4 motion-safe:animate-[rise_240ms_var(--ease-out)_backwards]"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div role={error ? "alert" : "status"} className="grid min-w-0 gap-1">
          <h2 className="flex items-center gap-2 font-display text-sm">
            {!ready && !error && (
              <Sparkles
                aria-hidden="true"
                className="ai-pulse size-4 shrink-0 text-cobalt"
                strokeWidth={1.75}
              />
            )}
            {ready && (
              <CheckCircle2 aria-hidden="true" className="size-4 shrink-0 text-ok" strokeWidth={2} />
            )}
            {heading}
          </h2>
          {!ready && !error && (
            <p className="text-sm text-ink-2">
              {AI_STAGES[displayStage]} Поки готується чернетка, можна редагувати поточний план.
            </p>
          )}
          {ready && result.data && (
            <p className="text-sm text-ink-2">
              Дисциплін: {result.data.items.length} · Кредитів: {formatCredits(result.data.total_credits)}
            </p>
          )}
        </div>
        {ready && (
          <Button onClick={() => openDraft(onOpen)}>Відкрити чернетку</Button>
        )}
        {statusError && (
          <Button variant="ghost" disabled={checking} onClick={() => void checkStatus()}>
            Перевірити стан
          </Button>
        )}
      </div>
      {!!generation?.notices.length && (
        <ul className="mt-3 grid list-disc gap-1 rounded-[10px] bg-warn-bg py-2.5 pr-3 pl-7 text-sm text-warn">
          {generation.notices.map(({ code, course_id, message }) => (
            <li key={`${code}:${course_id}:${message}`}>{message}</li>
          ))}
        </ul>
      )}
    </section>
  );
}


export function generationFailureMessage(error?: string | null, code?: string | null): string {
  if (code === "AI_TIMEOUT") return "Вичерпано час генерації. Спробуйте ще раз.";
  if (code === "AI_UNAVAILABLE") return "AI-сервіс тимчасово недоступний. Спробуйте пізніше.";
  if (code === "SNAPSHOT_MISSING") return "Побажання не збережено. Запустіть генерацію ще раз.";
  if (code === "INSUFFICIENT_COURSE_CANDIDATES") {
    return "У каталозі недостатньо дисциплін для плану та альтернатив. Змініть побажання або зверніться до адміністратора.";
  }
  if (error?.startsWith("INSUFFICIENT_COURSE_CANDIDATES:")) {
    return "У каталозі недостатньо дисциплін для плану та альтернатив. Змініть побажання або зверніться до адміністратора для оновлення каталогу.";
  }
  if (code === "AI_CONTEXT_TOO_LARGE" || error?.startsWith("AI_CONTEXT_TOO_LARGE:")) {
    return "Дані для генерації перевищують допустимий розмір. Уточніть побажання або оберіть іншу сертифікатну програму.";
  }
  return "Не вдалося згенерувати план. Спробуйте ще раз.";
}
