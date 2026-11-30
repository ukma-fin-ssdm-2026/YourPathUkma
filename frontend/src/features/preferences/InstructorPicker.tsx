// Використання ШІ: початковий компонент створено Claude (Anthropic); перевірка: instructors.test.tsx.
// Використання ШІ: Codex завершив стани пошуку та доступний вибір #324.
// Перевірка: регресії Vitest, TypeScript, ESLint і браузер.
import { useId, useRef, useState } from "react";
import type { Instructor } from "../../api/types";
import { Button } from "../../ui/Button";
import { useDebouncedValue } from "../catalog/useDebouncedValue";
import { useInstructors } from "./usePreferences";

export function InstructorPicker({
  title,
  disabled = false,
  searchLabel,
  selectedIds,
  otherIds,
  names,
  onAdd,
  onRemove,
}: {
  title: string;
  disabled?: boolean;
  searchLabel: string;
  selectedIds: number[];
  otherIds: number[];
  names: Map<number, string>;
  onAdd: (instructor: Instructor) => void;
  onRemove: (id: number) => void;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const search = text.trim();
  const term = useDebouncedValue(search, 500);
  const query = useInstructors(term);
  const active = search.length >= 2;
  const current = search === term;
  const loading = active && (!current || query.isPending || query.isFetching);
  const ready = active && current && query.isSuccess && !query.isFetching;
  const failed = active && current && query.isError && !query.isFetching;
  const found = ready ? query.data.instructors : [];
  // Both the new text and the debounced query must match before offering results.
  const options = found.filter(
    (item) => !selectedIds.includes(item.id) && !otherIds.includes(item.id),
  );
  let status = announcement;
  if (active && !announcement) {
    status = loading ? "Шукаємо викладачів…" : "";
    if (ready) {
      status =
        found.length === 0
          ? "Викладачів не знайдено. Спробуйте інше ім’я або прізвище."
          : options.length === 0
            ? "Усі знайдені викладачі вже додані до одного зі списків."
            : `Знайдено варіантів: ${options.length}. Оберіть «Додати» біля потрібного викладача.`;
    }
  }

  function add(instructor: Instructor) {
    onAdd(instructor);
    setText("");
    setAnnouncement(
      `Додано: «${instructor.full_name}». Збережіть побажання, щоб підтвердити вибір.`,
    );
    input.current?.focus();
  }

  return (
    <section aria-label={title} className="grid min-w-0 content-start gap-2">
      <h3 className="font-display text-sm">{title}</h3>
      <input
        ref={input}
        disabled={disabled}
        id={id}
        type="search"
        aria-label={searchLabel}
        aria-describedby={`${id}-hint ${id}-status`}
        aria-controls={options.length > 0 ? `${id}-results` : undefined}
        placeholder="Ім’я або прізвище"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setAnnouncement("");
        }}
        className="min-h-11 w-full rounded-[10px] border border-rule bg-paper px-3 py-2 text-base disabled:cursor-not-allowed disabled:opacity-50 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
      />
      <p id={`${id}-hint`} className="text-sm text-ink-2">
        Введіть щонайменше 2 символи та оберіть викладача зі списку. Додавайте викладачів по одному.
      </p>
      <p
        id={`${id}-status`}
        role="status"
        aria-atomic="true"
        className="text-sm text-ink-2 empty:hidden"
      >
        {status}
      </p>
      {failed && (
        <div className="grid justify-items-start gap-2">
          <p role="alert" className="text-sm text-bad">
            Не вдалося завантажити викладачів. Спробуйте ще раз.
          </p>
          <Button
            variant="ghost"
            size="sm"
            disabled={disabled}
            onClick={() => void query.refetch()}
          >
            Повторити пошук
          </Button>
        </div>
      )}
      {ready && found.length > 0 && options.length === 0 && (
        <p className="text-sm text-ink-2">
          Щоб перенести викладача до іншого списку, спочатку приберіть його з поточного.
        </p>
      )}
      {options.length > 0 && (
        <ul
          id={`${id}-results`}
          aria-label={`Результати пошуку: ${title}`}
          className="grid gap-1 rounded-[10px] border border-rule bg-surface p-1.5"
        >
          {options.map((item) => (
            <li key={item.id} className="flex min-w-0 items-center justify-between gap-2 px-2 py-1">
              <span className="min-w-0 [overflow-wrap:anywhere]">{item.full_name}</span>
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Додати ${item.full_name}`}
                disabled={disabled}
                onClick={() => add(item)}
                className="min-h-11 shrink-0 text-cobalt"
              >
                Додати
              </Button>
            </li>
          ))}
        </ul>
      )}
      {ready && query.data.pagination.has_more && (
        <p className="text-sm text-ink-2">
          Є інші збіги. Уточніть ім’я або прізвище, щоб знайти потрібного викладача.
        </p>
      )}
      <div className="flex min-w-0 flex-wrap gap-1.5">
        {selectedIds.map((instructorId) => {
          const name = names.get(instructorId) ?? `Викладач #${instructorId}`;
          return (
            <span
              key={instructorId}
              className="inline-flex max-w-full items-center gap-1.5 rounded-full bg-paper py-1 pl-3 pr-1 text-sm"
            >
              <span className="min-w-0 [overflow-wrap:anywhere]">{name}</span>
              <button
                type="button"
                aria-label={`Прибрати ${name}`}
                disabled={disabled}
                onClick={() => {
                  onRemove(instructorId);
                  setAnnouncement(
                    `Прибрано: «${name}». Збережіть побажання, щоб підтвердити зміну.`,
                  );
                  input.current?.focus();
                }}
                className="grid size-11 shrink-0 cursor-pointer place-items-center rounded-full text-ink-2 disabled:cursor-not-allowed disabled:opacity-50 hover:bg-surface focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
              >
                <svg
                  aria-hidden="true"
                  viewBox="0 0 20 20"
                  className="size-4"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                >
                  <path d="m5 5 10 10M15 5 5 15" />
                </svg>
              </button>
            </span>
          );
        })}
      </div>
    </section>
  );
}
