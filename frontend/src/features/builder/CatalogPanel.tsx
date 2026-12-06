// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: catalog.test.tsx.
// Codex додав мобільну навігацію. Перевірка — браузер.
// Використання ШІ: Codex додав пошук і фільтр факультету. Перевірка: catalog.test.tsx.
import { useMemo, useState } from "react";
import { ApiError } from "../../api/errors";
import type { Discipline } from "../../api/types";
import { creditsWord, formatCredits } from "../../lib/credits";
import { trimesterLabel, type Trimester } from "../../lib/trimester";
import { Segmented } from "../../ui/Segmented";
import { Pagination } from "../catalog/Pagination";
import { PAGE_SIZE, SEARCH_MAX_LENGTH, type DisciplineFilters } from "../catalog/filters";
import { useDebouncedValue } from "../catalog/useDebouncedValue";
import { useCatalogFaculties, useDirections, useDisciplines } from "../catalog/useDisciplines";
import { DraggableRow } from "./dnd";
import { isFreeElective, type BuilderPlan } from "./plan";

const TRIMESTERS = [
  { value: 0, label: "Усі" },
  { value: 1, label: "Осінь" },
  { value: 2, label: "Весна" },
  { value: 3, label: "Літо" },
];

const fieldClass =
  "w-full rounded-[10px] border border-rule bg-paper px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt";

export type RowState = "available" | "in-plan" | "normative" | "taken" | "unknown";

const REASON: Record<Exclude<RowState, "available">, string> = {
  "in-plan": "Вже в плані",
  normative: "Додав деканат",
  taken: "Вже пройдено",
  unknown: "Семестри потребують уточнення",
};

export function CatalogRow({
  discipline,
  state,
  free,
  onAdd,
}: {
  discipline: Discipline;
  state: RowState;
  free: boolean;
  onAdd: (discipline: Discipline) => void;
}) {
  const disabled = state !== "available";
  return (
    <div
      className={
        "grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1 rounded-[10px] bg-paper px-3 py-2.5 transition-[translate,opacity] duration-200 ease-out " +
        (disabled ? "opacity-60" : "hover:-translate-y-0.5")
      }
    >
      <div className="min-w-0">
        <b className="break-words font-semibold">{discipline.title}</b>
        <small className="block break-words text-ink-2">
          {discipline.instructor} · {trimesterLabel(discipline.trimester as Trimester)} ·{" "}
          {formatCredits(discipline.credits)} {creditsWord(discipline.credits)}
        </small>
        {discipline.semester_mode === "continuation" &&
          discipline.offerings &&
          discipline.offerings.length > 1 && (
            <small className="block text-ink-2">
              Обов’язкове продовження:{" "}
              {discipline.offerings
                .map(
                  (o) =>
                    `${trimesterLabel(o.trimester as Trimester)} — ${formatCredits(o.credits)} кр.`,
                )
                .join(", ")}
            </small>
          )}
        <div className="mt-1 flex flex-wrap gap-1.5 text-[11px]">
          {free ? (
            <span className="rounded-full px-2 py-px text-violet-text ring-1 ring-inset ring-violet">
              вільний вибір
            </span>
          ) : (
            <span className="rounded-full px-2 py-px text-cobalt ring-1 ring-inset ring-cobalt">
              профорієнтовна
            </span>
          )}
          {disabled && <span className="text-ink-2">{REASON[state]}</span>}
        </div>
      </div>
      <button
        type="button"
        aria-label={`Додати ${discipline.title}`}
        disabled={disabled}
        onClick={() => onAdd(discipline)}
        className="size-9 cursor-pointer rounded-[10px] bg-cobalt text-lg text-on-accent transition-transform duration-150 ease-out active:scale-[.94] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt disabled:cursor-not-allowed disabled:bg-rule disabled:text-ink-2"
      >
        +
      </button>
    </div>
  );
}

export function CatalogPanel({
  plan,
  normativeIds,
  takenIds,
  takenTerms = [],
  onAdd,
  draggable = false,
}: {
  plan: BuilderPlan;
  normativeIds: number[];
  takenIds: number[];
  takenTerms?: { course_id: number; academic_year: number; trimester: number }[];
  onAdd: (discipline: Discipline) => void;
  /** Малює ручку перетягування; потребує BuilderDnd вище по дереву. */
  draggable?: boolean;
}) {
  const [trimester, setTrimester] = useState(0);
  const [direction, setDirection] = useState("");
  const [instructor, setInstructor] = useState("");
  const [search, setSearch] = useState("");
  const [faculty, setFaculty] = useState("");
  const [page, setPage] = useState(1);
  const debouncedInstructor = useDebouncedValue(instructor, 500);
  const q = useDebouncedValue(search.trim(), 300);

  const filters: DisciplineFilters = useMemo(
    () => ({
      ...(trimester ? { trimester: trimester as 1 | 2 | 3 } : {}),
      ...(direction ? { direction } : {}),
      ...(q ? { q } : {}),
      ...(faculty ? { faculty } : {}),
      ...(debouncedInstructor.trim() ? { instructor: debouncedInstructor.trim() } : {}),
    }),
    [trimester, direction, q, faculty, debouncedInstructor],
  );
  const query = useDisciplines(filters, page);
  const directions = useDirections().data?.directions ?? [];
  const faculties = useCatalogFaculties();
  const items = query.data?.disciplines ?? [];

  function stateOf(discipline: Discipline): RowState {
    if (plan.items.some((item) => item.course_id === discipline.id)) return "in-plan";
    if (normativeIds.includes(discipline.id)) return "normative";
    if (takenIds.includes(discipline.id)) {
      const records = takenTerms.filter((record) => record.course_id === discipline.id);
      const unfinishedContinuation =
        discipline.semester_mode === "continuation" &&
        records.length > 0 &&
        records.every((record) => record.academic_year === plan.academic_year) &&
        discipline.offerings?.some(
          (offering) => !records.some((record) => record.trimester === offering.trimester),
        );
      if (!unfinishedContinuation) return "taken";
    }
    if (discipline.offerings && discipline.offerings.length === 0) return "unknown";
    return "available";
  }

  let list;
  if (query.isPending) {
    list = (
      <div aria-label="Завантажуємо каталог" aria-busy="true" className="grid gap-2">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="h-16 shimmer rounded-[10px] bg-rule" />
        ))}
      </div>
    );
  } else if (query.isError) {
    list = (
      <p role="alert" className="rounded-[10px] bg-bad-bg px-4 py-3 text-bad">
        {query.error instanceof ApiError ? query.error.message : "Не вдалося завантажити каталог"}
      </p>
    );
  } else if (items.length === 0) {
    list = <p className="py-6 text-center text-ink-2">Нічого не знайдено</p>;
  } else {
    list = (
      <div className="grid gap-2">
        {items.flatMap((course) => {
          const options =
            course.semester_mode === "alternatives" && course.offerings?.length
              ? course.offerings.filter((offering) => !trimester || offering.trimester === trimester).map((offering) => ({
                  ...course,
                  trimester: offering.trimester,
                  credits: offering.credits,
                }))
              : [course];
          return options.map((discipline) => {
            const state = stateOf(discipline);
            const row = (
              <CatalogRow
                discipline={discipline}
                state={state}
                free={isFreeElective(discipline)}
                onAdd={onAdd}
              />
            );
            return draggable ? (
              <DraggableRow
                key={`${discipline.id}-${discipline.trimester}`}
                discipline={discipline}
                disabled={state !== "available"}
              >
                {row}
              </DraggableRow>
            ) : (
              <div key={`${discipline.id}-${discipline.trimester}`} className="rise">
                {row}
              </div>
            );
          });
        })}
      </div>
    );
  }

  return (
    <aside
      aria-label="Каталог вибіркових"
      className="grid content-start gap-3 rounded-2xl border border-rule bg-surface p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="builder-catalog" tabIndex={-1} className="scroll-mt-20 font-display text-[15px]">
          Каталог вибіркових
        </h2>
        {draggable && (
          <a
            href="#builder-trimesters"
            className="text-sm font-medium text-cobalt underline lg:hidden"
          >
            До триместрів
          </a>
        )}
      </div>
      <div className="grid gap-1.5">
        <label htmlFor="b-search" className="text-sm font-semibold">Пошук дисциплін</label>
        <input
          id="b-search"
          type="search"
          maxLength={SEARCH_MAX_LENGTH}
          className={fieldClass}
          placeholder="Назва дисципліни"
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
            setPage(1);
          }}
        />
      </div>
      <Segmented
        value={trimester}
        options={TRIMESTERS}
        ariaLabel="Триместр"
        onChange={(value) => {
          setTrimester(value);
          setPage(1);
        }}
      />
      <div className="grid gap-1.5">
        <label htmlFor="b-faculty" className="text-sm font-semibold">Факультет</label>
        <select
          id="b-faculty"
          className={fieldClass}
          value={faculty}
          disabled={faculties.isPending || faculties.isError}
          onChange={(event) => {
            setFaculty(event.target.value);
            setPage(1);
          }}
        >
          <option value="">Усі факультети</option>
          {faculties.data?.faculties.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
        {faculties.isError && <small className="text-ink-2">Не вдалося завантажити факультети</small>}
      </div>
      <div className="grid gap-1.5">
        <label htmlFor="b-direction" className="text-sm font-semibold">
          Напрямок
        </label>
        <select
          id="b-direction"
          className={fieldClass}
          value={direction}
          onChange={(event) => {
            setDirection(event.target.value);
            setPage(1);
          }}
        >
          <option value="">Усі напрямки</option>
          {directions.map((item) => (
            <option key={item.id} value={item.name}>
              {item.name}
            </option>
          ))}
        </select>
      </div>
      <div className="grid gap-1.5">
        <label htmlFor="b-instructor" className="text-sm font-semibold">
          Викладач
        </label>
        <input
          id="b-instructor"
          className={fieldClass}
          placeholder="Прізвище"
          value={instructor}
          onChange={(event) => {
            setInstructor(event.target.value);
            setPage(1);
          }}
        />
      </div>
      <div className="max-h-[520px] overflow-auto">{list}</div>
      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={query.data?.pagination.total ?? 0}
        onPage={setPage}
      />
    </aside>
  );
}
