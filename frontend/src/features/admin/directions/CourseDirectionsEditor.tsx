// Використання ШІ: Codex додав ручне призначення й перемикач підказок. Перевірка: Vitest.
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useConfig } from "../../../api/config";
import { request } from "../../../api/client";
import type { Discipline, Direction } from "../../../api/types";
import { Button } from "../../../ui/Button";
import { Card } from "../../../ui/Card";

const field = "w-full rounded-lg border border-rule bg-surface px-3 py-2 text-sm";

export function CourseDirectionsEditor({ directions }: { directions: Direction[] }) {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [courseId, setCourseId] = useState<number>();
  const config = useConfig();
  const courses = useQuery({
    queryKey: ["disciplines", "direction-editor", search],
    enabled: !!search,
    queryFn: ({ signal }) => request<{ disciplines: Discipline[] }>("/disciplines", {
      signal, query: { q: search, limit: 30 },
    }),
  });
  const course = courses.data?.disciplines.find((item) => item.id === courseId);
  return (
    <Card className="mt-5 grid gap-4">
      <h2 className="font-display text-base">Напрямки дисципліни</h2>
      <form className="flex items-end gap-2" onSubmit={(event) => {
        event.preventDefault();
        setCourseId(undefined);
        setSearch(query.trim());
      }}>
        <label className="grid flex-1 gap-1">Назва дисципліни
          <input className={field} value={query} maxLength={120} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <Button type="submit" disabled={!query.trim()}>Знайти</Button>
      </form>
      {courses.isError && <p role="alert">Не вдалося знайти дисципліни.</p>}
      {courses.data && (courses.data.disciplines.length ? (
        <label className="grid gap-1">Дисципліна
          <select className={field} value={courseId ?? ""} onChange={(event) => setCourseId(Number(event.target.value))}>
            <option value="" disabled>Обрати дисципліну</option>
            {courses.data.disciplines.map((item) => <option key={item.id} value={item.id}>{item.title} · {item.faculty || `#${item.id}`}</option>)}
          </select>
        </label>
      ) : <p>Дисциплін не знайдено.</p>)}
      {course && <DirectionChoices key={course.id} course={course} directions={directions}
        suggestionsEnabled={config.data?.features.direction_suggestions === true} />}
    </Card>
  );
}

function DirectionChoices({ course, directions, suggestionsEnabled }: {
  course: Discipline;
  directions: Direction[];
  suggestionsEnabled: boolean;
}) {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState(() => directions.filter((item) => course.directions?.includes(item.name)).map((item) => item.id));
  const [showSuggestions, setShowSuggestions] = useState(false);
  const path = `/admin/disciplines/${course.id}`;
  const save = useMutation({
    mutationFn: () => request<Discipline>(`${path}/directions`, { method: "PUT", body: { direction_ids: selected } }),
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: ["disciplines"] }); },
  });
  const suggest = useQuery({
    queryKey: ["admin", "direction-suggestions", course.id],
    enabled: showSuggestions && suggestionsEnabled,
    retry: false,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) => request<{ suggestions: { direction_id: number }[] }>(
      `${path}/direction-suggestions`, { method: "POST", signal },
    ),
  });
  const recommended = directions.filter((item) => suggest.data?.suggestions.some((entry) => entry.direction_id === item.id));
  return (
    <div className="grid gap-3">
      <fieldset className="grid gap-2 sm:grid-cols-2" disabled={save.isPending}>
        <legend className="mb-2 font-semibold">Тематичні напрямки</legend>
        {directions.map((direction) => (
          <label key={direction.id} className="flex items-start gap-2 text-sm">
            <input type="checkbox" checked={selected.includes(direction.id)} onChange={(event) => {
              const checked = event.target.checked;
              setSelected((previous) => checked ? [...previous, direction.id] : previous.filter((id) => id !== direction.id));
              save.reset();
            }} />
            {direction.name}
          </label>
        ))}
      </fieldset>
      <label className="flex items-center gap-2 text-sm font-medium">
        <input type="checkbox" checked={showSuggestions} onChange={(event) => setShowSuggestions(event.target.checked)} />
        Показувати підказки напрямків
      </label>
      {showSuggestions && !suggestionsEnabled && <p role="status">Підказки напрямків зараз недоступні.</p>}
      {showSuggestions && suggestionsEnabled && (
        <div className="flex flex-wrap items-center gap-2">
          {suggest.isFetching && <p role="status">Шукаємо напрямки…</p>}
          {suggest.isError && (
            <>
              <p role="alert">Не вдалося отримати рекомендації.</p>
              <Button variant="ghost" onClick={() => void suggest.refetch()}>Повторити</Button>
            </>
          )}
          {suggest.isSuccess && !recommended.length && <p>Рекомендацій поки немає.</p>}
          {recommended.map((direction) => (
            <Button key={direction.id} size="sm" variant="ghost" disabled={selected.includes(direction.id) || save.isPending}
              onClick={() => { setSelected((previous) => [...previous, direction.id]); save.reset(); }}>
              Додати {direction.name}
            </Button>
          ))}
        </div>
      )}
      <div className="flex items-center gap-3">
        <Button onClick={() => save.mutate()} disabled={save.isPending}>Зберегти напрямки</Button>
        {save.isSuccess && <p role="status">Напрямки збережено.</p>}
        {save.isError && <p role="alert">Не вдалося зберегти напрямки.</p>}
      </div>
    </div>
  );
}
