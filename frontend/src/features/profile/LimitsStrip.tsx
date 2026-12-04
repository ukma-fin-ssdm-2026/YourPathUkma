// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: profile.test.tsx.
import type { Credits } from "../../api/types";
import { creditsPercent, formatCredits } from "../../lib/credits";
import { CountUp } from "../../ui/CountUp";

function Limit({
  label,
  used,
  limit,
  barClass,
  warnNearLimit = false,
}: {
  label: string;
  used: number;
  limit: number;
  barClass: string;
  warnNearLimit?: boolean;
}) {
  const percent = creditsPercent(used, limit);
  const remaining = Math.max(0, limit - used);
  const near = warnNearLimit && percent >= 90;
  return (
    <div className="p-1">
      <div className="flex items-baseline justify-between gap-2 text-sm text-ink-2">
        <span>{label}</span>
        <span className={`text-xs tabular-nums ${near ? "font-semibold text-warn" : ""}`}>
          залишилось {formatCredits(remaining)}
        </span>
      </div>
      <div className="font-display text-2xl">
        <CountUp value={used} />{" "}
        <small className="font-sans text-sm text-ink-2">з {formatCredits(limit)}</small>
      </div>
      <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-rule">
        <div
          role="progressbar"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={limit}
          aria-valuenow={used}
          className={`bar-grow h-full rounded-full ${barClass}`}
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
}

export function LimitsStrip({ credits }: { credits: Credits }) {
  return (
    <div className="grid gap-6 sm:grid-cols-3">
      {credits.complete === false && (
        <p className="sm:col-span-3">Підсумки неповні: бракує семестрових кредитів.</p>
      )}
      <Limit
        label="Усього"
        used={credits.total_used}
        limit={credits.total_limit}
        barClass="bg-ink"
      />
      <Limit
        label="Профорієнтовні"
        used={credits.professional_used}
        limit={credits.professional_limit}
        barClass="bg-cobalt"
      />
      <Limit
        label="Вільний вибір"
        used={credits.free_choice_used}
        limit={credits.free_choice_limit}
        barClass="bg-violet"
        warnNearLimit
      />
    </div>
  );
}
