// Використання ШІ: файл створено за допомогою Claude (Anthropic), додано інтерактивне підсвічування за допомогою Antigravity (Google DeepMind). Перевірка: profile.test.tsx.
// Codex додав кредити з архіву САЗ. Перевірка: profile.test.tsx.
import { useState, type CSSProperties } from "react";
import type { AcademicYear } from "../../api/types";
import { creditsWord, formatCredits } from "../../lib/credits";
import { buildLedgerRow, sumByCategory } from "./ledger";

const COURSES = [1, 2, 3, 4];

const TONES = {
  normative: "bg-normative",
  professional: "bg-cobalt",
  free_choice: "bg-violet",
  empty: "bg-rule",
} as const;

type ToneKey = keyof typeof TONES;

function academicYearLabel(year: number): string {
  return `${year}/${String(year + 1).slice(2)}`;
}

function Row({
  course,
  data,
  highlighted,
}: {
  course: number;
  data: AcademicYear | undefined;
  highlighted: ToneKey | null;
}) {
  const records = data?.records ?? [];
  const yearLabel = data ? academicYearLabel(data.academic_year) : undefined;
  const row = buildLedgerRow(records);
  const breakdown = data ? sumByCategory(records) : null;
  const titleText = breakdown
    ? `${course} курс (${academicYearLabel(data!.academic_year)}): Норм. ${formatCredits(breakdown.normative)} · Проф. ${formatCredits(breakdown.professional)} · Вільн. ${formatCredits(breakdown.free_choice)}`
    : `${course} курс: даних немає`;
  let position = 0;
  const cells = (Object.keys(TONES) as ToneKey[]).flatMap((tone) =>
    Array.from({ length: row[tone] }, (_, index) => {
      const dimmed = highlighted !== null && tone !== highlighted;
      return (
        <i
          key={`${tone}-${index}`}
          className={`cell-in block aspect-square rounded-[2px] transition-opacity duration-200 ${TONES[tone]} ${dimmed ? "opacity-25" : ""}`}
          style={{ "--i": position++, "--row": course } as CSSProperties}
        />
      );
    }),
  );
  return (
    <div
      role="group"
      aria-label={yearLabel ? `${course} курс · ${yearLabel}` : `${course} курс`}
      title={titleText}
      className="group grid grid-cols-[78px_1fr_64px] items-center gap-4 rounded-lg px-1.5 py-1 transition-colors duration-150 hover:bg-paper/70"
    >
      <div className="font-semibold">
        {course} курс
        <small className="block text-xs font-normal text-ink-2">
          {yearLabel ?? " "}
        </small>
      </div>
      <div className="grid grid-cols-[repeat(60,1fr)] gap-0.5" aria-hidden="true">
        {cells}
      </div>
      <div className="text-right font-semibold tabular-nums">
        {data ? formatCredits(data.total_credits) : "—"}
      </div>
    </div>
  );
}

export function CreditsLedger({ years }: { years: AcademicYear[] }) {
  const [highlighted, setHighlighted] = useState<ToneKey | null>(null);
  const totals = sumByCategory(
    years.flatMap((year) => year.records),
  );
  const total = totals.normative + totals.professional + totals.free_choice;
  const summary =
    `Набрано ${formatCredits(total)} ${creditsWord(total)}: нормативні ${formatCredits(totals.normative)}, ` +
    `профорієнтовні ${formatCredits(totals.professional)}, вільний вибір ${formatCredits(totals.free_choice)}`;
  const legend: { key: ToneKey; tone: string; label: string; value: number }[] = [
    { key: "normative", tone: TONES.normative, label: "Нормативні", value: totals.normative },
    { key: "professional", tone: TONES.professional, label: "Профорієнтовні", value: totals.professional },
    { key: "free_choice", tone: TONES.free_choice, label: "Вільний вибір", value: totals.free_choice },
  ];
  return (
    <div>
      <span role="img" aria-label={summary} className="sr-only" />
      <div className="grid gap-1.5">
        {COURSES.map((course) => (
          <Row
            key={course}
            course={course}
            data={years.find((year) => year.course_year === course)}
            highlighted={highlighted}
          />
        ))}
      </div>
      <ul className="mt-6 flex flex-wrap gap-5 border-t border-rule pt-5">
        {legend.map((item) => (
          <li key={item.label}>
            <button
              type="button"
              onMouseEnter={() => setHighlighted(item.key)}
              onMouseLeave={() => setHighlighted(null)}
              onFocus={() => setHighlighted(item.key)}
              onBlur={() => setHighlighted(null)}
              className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1 text-left transition-colors duration-150 hover:bg-paper focus-visible:outline-2 focus-visible:outline-cobalt"
            >
              <i aria-hidden="true" className={`block size-3 rounded-[3px] ${item.tone}`} />
              <b className="font-semibold">{item.label}</b>
              <span className="tabular-nums text-ink-2">{formatCredits(item.value)}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
