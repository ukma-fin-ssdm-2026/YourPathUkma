// Використання ШІ: Codex позначив submitted як актуальний план (#293). Перевірка — ui.test.tsx.
// Використання ШІ: файл створено за допомогою Claude (Anthropic), оновлено іконки за допомогою Antigravity (Google DeepMind). Перевірка: ui.test.tsx.
import type { ReactNode } from "react";
import { CheckCircle2, Clock, FileEdit } from "lucide-react";

export type PlanStatus = "draft" | "submitted" | "awaiting_deanery" | "approved";

type Tone = "neutral" | "info" | "warn" | "ok" | "bad";

const tones: Record<Tone, string> = {
  neutral: "bg-paper text-ink-2 ring-1 ring-inset ring-rule",
  info: "bg-info-bg text-cobalt",
  warn: "bg-warn-bg text-warn",
  ok: "bg-ok-bg text-ok",
  bad: "bg-bad-bg text-bad",
};

export function Badge({
  tone,
  icon,
  children,
}: {
  tone: Tone;
  icon?: ReactNode;
  children: ReactNode;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${tones[tone]}`}
    >
      {icon && <span aria-hidden="true" className="shrink-0">{icon}</span>}
      {children}
    </span>
  );
}

const statusView: Record<PlanStatus, { tone: Tone; label: string; icon: ReactNode }> = {
  draft: { tone: "neutral", label: "Чернетка", icon: <FileEdit className="size-3" strokeWidth={2} /> },
  submitted: { tone: "info", label: "Актуальний план", icon: <CheckCircle2 className="size-3" /> },
  awaiting_deanery: {
    tone: "warn",
    label: "Очікує деканату",
    icon: <Clock className="size-3" strokeWidth={2} />,
  },
  approved: {
    tone: "ok",
    label: "Затверджено",
    icon: <CheckCircle2 className="size-3" strokeWidth={2} />,
  },
};

export function StatusBadge({ status }: { status: PlanStatus }) {
  const view = statusView[status];
  return (
    <Badge tone={view.tone} icon={view.icon}>
      {view.label}
    </Badge>
  );
}
