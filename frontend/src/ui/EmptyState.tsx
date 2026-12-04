// Використання ШІ: файл створено за допомогою Antigravity (Google DeepMind). Перевірка: npm run typecheck, lint.
import type { ReactNode } from "react";

export function EmptyState({
  icon,
  title,
  description,
  action,
}: {
  icon: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="grid justify-items-center gap-3 rounded-2xl border-2 border-dashed border-rule bg-surface/50 px-6 py-10 text-center">
      <div
        aria-hidden="true"
        className="grid size-12 place-items-center rounded-full border border-rule bg-paper text-ink-2"
      >
        {icon}
      </div>
      <p className="font-display text-base">{title}</p>
      {description && <p className="max-w-[42ch] text-ink-2">{description}</p>}
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}
