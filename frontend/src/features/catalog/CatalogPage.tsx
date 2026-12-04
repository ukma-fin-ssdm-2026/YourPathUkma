// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: catalog-ui.test.tsx.
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
import { useEffect, useMemo, useState } from "react";
import { Search } from "lucide-react";
import { useLocation, useSearchParams } from "react-router";
import { useConfig } from "../../api/config";
import { ApiError } from "../../api/errors";
import type { Discipline } from "../../api/types";
import { Button } from "../../ui/Button";
import { EmptyState } from "../../ui/EmptyState";
import { CatalogFilters } from "./CatalogFilters";
import { DisciplineCard } from "./DisciplineCard";
import { DisciplineDetailDrawer } from "./DisciplineDetailDrawer";
import { Pagination } from "./Pagination";
import { PAGE_SIZE, filtersFromParams, paramsFromFilters, type DisciplineFilters } from "./filters";
import { useDirections, useDisciplines } from "./useDisciplines";

function SkeletonGrid() {
  return (
    <div aria-label="Завантажуємо каталог" aria-busy="true" className="grid gap-4 sm:grid-cols-2">
      {Array.from({ length: 6 }, (_, index) => (
        <div key={index} className="h-44 shimmer rounded-2xl bg-rule" />
      ))}
    </div>
  );
}

export function CatalogPage() {
  const [params, setParams] = useSearchParams();
  const { key: locationKey } = useLocation();
  const { filters, page } = useMemo(() => filtersFromParams(params), [params]);
  const disciplines = useDisciplines(filters, page);
  const directions = useDirections();
  const config = useConfig();
  const [inspected, setInspected] = useState<Discipline | null>(null);

  // Викладач вводиться текстом: оновлюємо адресу лише після паузи, щоб не слати запит на кожну літеру.
  const [instructorEdit, setInstructorEdit] = useState<{
    locationKey: string;
    value: string;
  } | null>(null);
  const pendingInstructor =
    instructorEdit?.locationKey === locationKey ? instructorEdit.value : null;
  if (instructorEdit && pendingInstructor === null) setInstructorEdit(null);

  useEffect(() => {
    if (pendingInstructor === null) return;
    const instructor = pendingInstructor.trim() || undefined;
    if (instructor === filters.instructor) return;
    const timer = setTimeout(() => {
      setParams(paramsFromFilters({ ...filters, instructor }, 1), { replace: true });
    }, 500);
    return () => clearTimeout(timer);
  }, [pendingInstructor, filters, setParams]);

  function changeFilters(next: DisciplineFilters) {
    const instructor =
      pendingInstructor === null ? next.instructor : pendingInstructor.trim() || undefined;
    setParams(paramsFromFilters({ ...next, instructor }, 1));
  }
  function reset() {
    setInstructorEdit(null);
    setParams(new URLSearchParams());
  }

  const total = disciplines.data?.pagination.total ?? 0;
  const items = disciplines.data?.disciplines ?? [];

  let content;
  if (disciplines.isPending) {
    content = <SkeletonGrid />;
  } else if (disciplines.isError) {
    const error = disciplines.error;
    content = (
      <div role="alert" className="rounded-2xl bg-bad-bg p-5 text-bad">
        <p>{error instanceof ApiError ? error.message : "Не вдалося завантажити каталог"}</p>
        {error instanceof ApiError && error.requestId && (
          <p className="mt-1 text-sm">Код помилки: {error.requestId}</p>
        )}
        <Button
          variant="ghost"
          size="sm"
          className="mt-3"
          onClick={() => void disciplines.refetch()}
        >
          Спробувати ще раз
        </Button>
      </div>
    );
  } else if (items.length === 0) {
    content = (
      <EmptyState
        icon={<Search className="size-5" strokeWidth={1.75} />}
        title="Нічого не знайдено"
        description="Змініть фільтри або скиньте їх, щоб побачити всі дисципліни."
        action={<Button onClick={reset}>Скинути фільтри</Button>}
      />
    );
  } else {
    content = (
      <>
        <div className="grid gap-4 sm:grid-cols-2">
          {items.map((discipline, index) => (
            <DisciplineCard
              key={discipline.id}
              index={index}
              discipline={discipline}
              reviewsUrl={config.data?.reviews_url}
              onInspect={setInspected}
            />
          ))}
        </div>
        <Pagination
          page={page}
          pageSize={PAGE_SIZE}
          total={total}
          onPage={(next) => setParams(paramsFromFilters(filters, next))}
        />
      </>
    );
  }

  return (
    <div>
      <div className="mb-5 flex flex-wrap items-baseline justify-between gap-3">
        <h1 className="font-display text-[22px]">Каталог вибіркових дисциплін</h1>
        {disciplines.data && <span className="text-ink-2">{total} дисциплін</span>}
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-[1fr_270px]">
        <section aria-label="Дисципліни" className="min-w-0">
          {content}
        </section>
        <aside aria-label="Фільтри" className="order-first lg:sticky lg:top-20 lg:order-last">
          <CatalogFilters
            filters={filters}
            directions={directions.data?.directions ?? []}
            instructor={pendingInstructor ?? filters.instructor ?? ""}
            onInstructorChange={(value) => setInstructorEdit({ locationKey, value })}
            onChange={changeFilters}
            onReset={reset}
          />
        </aside>
      </div>
      <DisciplineDetailDrawer
        discipline={inspected}
        reviewsUrl={config.data?.reviews_url}
        onClose={() => setInspected(null)}
      />
    </div>
  );
}
