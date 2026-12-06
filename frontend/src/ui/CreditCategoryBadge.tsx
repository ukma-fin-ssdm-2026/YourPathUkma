// Використання ШІ: Codex узгодив позначки категорій між каталогом і планами (#289). Перевірка: Vitest.
import type { Discipline } from "../api/types";

const categories = {
  free_choice: { label: "вільний вибір", color: "text-violet-text ring-violet" },
  professional: { label: "профорієнтовна", color: "text-cobalt ring-cobalt" },
  normative: { label: "нормативна", color: "text-ink-2 ring-rule" },
};

export function CreditCategoryBadge({ category }: { category: Discipline["credit_category"] }) {
  if (!category) return null;
  const { label, color } = categories[category];
  return <span className={`rounded-full px-2 py-px text-[11px] ring-1 ring-inset ${color}`}>{label}</span>;
}
