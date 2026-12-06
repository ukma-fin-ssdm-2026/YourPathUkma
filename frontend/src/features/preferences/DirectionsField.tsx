// Використання ШІ: файл створено за допомогою Claude (Anthropic), додано іконку вибору за допомогою Antigravity (Google DeepMind). Перевірка: form.test.tsx.
import { Check } from "lucide-react";
import type { Direction } from "../../api/types";
import { MAX_DIRECTIONS } from "./preferences";

export function DirectionsField({
  directions,
  value,
  onToggle,
  error,
}: {
  directions: Direction[];
  value: number[];
  onToggle: (id: number) => void;
  error?: string;
}) {
  const full = value.length >= MAX_DIRECTIONS;
  return (
    <section aria-labelledby="directions-title" className="grid gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="directions-title" className="font-display text-base">
          Напрямки розвитку
        </h2>
        <span className="font-display text-sm text-ink-2">
          {value.length} / {MAX_DIRECTIONS}
        </span>
      </div>
      {/* Використання ШІ: Codex уточнив вимогу FR-007 (#289). Перевірка: Vitest. */}
      <p className="text-ink-2">Оберіть від одного до трьох напрямків для рекомендацій.</p>
      <div className="flex flex-wrap gap-2">
        {directions.map((direction) => {
          const selected = value.includes(direction.id);
          return (
            <button
              key={direction.id}
              type="button"
              aria-pressed={selected}
              disabled={full && !selected}
              onClick={() => onToggle(direction.id)}
              className={
                "inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-4 py-1.5 font-medium transition-[transform,background-color,border-color] duration-150 ease-out active:scale-[.97] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt disabled:cursor-not-allowed disabled:opacity-45 " +
                (selected
                  ? "border-cobalt bg-cobalt text-on-accent"
                  : "border-rule text-ink hover:border-cobalt/50")
              }
            >
              {selected && <Check aria-hidden="true" className="size-3.5" strokeWidth={2.5} />}
              {direction.name}
            </button>
          );
        })}
      </div>
      {error && (
        <p role="alert" className="text-sm text-bad">
          {error}
        </p>
      )}
    </section>
  );
}
