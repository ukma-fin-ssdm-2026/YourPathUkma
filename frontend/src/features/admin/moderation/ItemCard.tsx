// Використання ШІ: Claude створив картку, Codex додав перегляд пропозиції САЗ. Перевірка: moderation.test.tsx.
// Використання ШІ: Codex додав класифікацію семестрів; перевірка: Vitest.
import { useState } from "react";
import type { ModerationItem } from "../../../api/types";
import { Badge } from "../../../ui/Badge";
import { Button } from "../../../ui/Button";
import { Card } from "../../../ui/Card";
import { CourseProposal } from "./CourseProposal";
import { describeDiff } from "./useModeration";

const TYPE_VIEW = {
  add: { tone: "ok", label: "Додавання" },
  update: { tone: "info", label: "Зміна" },
  remove: { tone: "warn", label: "Видалення" },
} as const;

export function ItemCard({
  item,
  selected,
  onSelect,
  onApprove,
  onReject,
  busy,
}: {
  item: ModerationItem;
  selected: boolean;
  /** Є лише для записів у черзі. */
  onSelect?: (checked: boolean) => void;
  onApprove: (semesterMode?: "unknown" | "alternatives" | "continuation") => void;
  onReject: (reason: string) => void;
  busy: boolean;
}) {
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [semesterMode, setSemesterMode] = useState<"unknown" | "alternatives" | "continuation">(
    "unknown",
  );
  const multipleSemesters =
    Array.isArray(item.payload.semesters) && item.payload.semesters.length > 1;
  const view = TYPE_VIEW[item.change_type];
  const title = typeof item.payload.title === "string" ? item.payload.title : null;
  const pending = item.status === "pending";

  return (
    <Card role="group" aria-label={`Запис ${item.id}`} className="rise flex flex-wrap gap-3">
      {onSelect && (
        <input
          type="checkbox"
          aria-label={`Вибрати запис ${item.id}`}
          checked={selected}
          onChange={(event) => onSelect(event.target.checked)}
          className="mt-1 size-4 shrink-0 accent-cobalt"
        />
      )}
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={view.tone}>{view.label}</Badge>
          <h2 className="font-medium wrap-anywhere">
            {title ??
              (item.course_id !== null ? `Дисципліна #${item.course_id}` : "Нова дисципліна")}
          </h2>
        </div>
        {item.change_type === "add" ? (
          <CourseProposal payload={item.payload} />
        ) : (
          <ul className="mt-2 space-y-0.5 text-ink-2">
            {describeDiff(item).map((line) => (
              <li key={line} className="break-words">
                {line}
              </li>
            ))}
          </ul>
        )}
        {!pending && item.reviewed_by && (
          <p className="mt-2 text-sm text-ink-2">Розглянув: {item.reviewed_by.full_name}</p>
        )}
        {pending && rejecting && (
          <div className="mt-3 flex flex-wrap items-end gap-2">
            <label className="flex min-w-[220px] flex-1 flex-col gap-1 text-sm font-medium">
              Причина (необов'язково)
              <input
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                className="rounded-[10px] border border-rule bg-surface px-3 py-2 font-normal"
              />
            </label>
            <Button
              variant="danger"
              size="sm"
              disabled={busy}
              onClick={() => onReject(reason.trim())}
            >
              Підтвердити відхилення
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setRejecting(false)}>
              Скасувати
            </Button>
          </div>
        )}
        {pending && multipleSemesters && !rejecting && (
          <label className="mt-3 flex flex-col gap-1 text-sm">
            Зв’язок між семестрами
            <select
              value={semesterMode}
              onChange={(event) => setSemesterMode(event.target.value as typeof semesterMode)}
            >
              <option value="unknown">Не визначено</option>
              <option value="alternatives">Незалежні варіанти</option>
              <option value="continuation">Обов’язкове продовження</option>
            </select>
          </label>
        )}
      </div>
      {pending && !rejecting && (
        <div
          className={`flex w-full shrink-0 flex-wrap gap-2 self-start ${
            item.change_type === "add" ? "justify-end" : "sm:w-auto"
          }`}
        >
          <Button
            size="sm"
            disabled={busy}
            onClick={() => onApprove(multipleSemesters ? semesterMode : undefined)}
          >
            Схвалити
          </Button>
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => setRejecting(true)}>
            Відхилити
          </Button>
        </div>
      )}
    </Card>
  );
}
