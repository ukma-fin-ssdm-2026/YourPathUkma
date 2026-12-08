// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: plans.test.tsx.
// Codex узгодив дії з доступністю конструктора. Перевірка — фронтенд-тести.
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
// Використання ШІ: Codex прибрав дію синхронізації та зберіг перегляд чернеток (#293). Перевірка — Vitest.
// Використання ШІ: Codex вирівняв текст кнопки перегляду в таблиці планів. Перевірка: Vitest і ESLint.
import { useMemo, useState, type CSSProperties } from "react";
import { Compass, Plus } from "lucide-react";
import { Link } from "react-router";
import { toast } from "sonner";
import { ApiError } from "../../api/errors";
import type { PlanResponse } from "../../api/types";
import { formatCredits } from "../../lib/credits";
import { Button } from "../../ui/Button";
import { Card } from "../../ui/Card";
import { EmptyState } from "../../ui/EmptyState";
import { TableSkeleton } from "../../ui/Skeleton";
import { StatusBadge } from "../../ui/Badge";
import { linkButtonClass, linkButtonSmClass, linkGhostClass } from "../../ui/linkButton";
import { Pagination } from "../catalog/Pagination";
import { FIRST_YEAR_PLAN_NOTICE, PLAN_PROFILE_REQUIRED, useMe } from "../profile/useMe";
import { ConfirmDialog } from "./ConfirmDialog";
import { courseHeading, groupPlansByCourse } from "./groupPlans";
import { PLANS_PAGE_SIZE, useDeletePlan, usePlans } from "./usePlans";

const LEVEL_LABEL = { low: "низьке", medium: "середнє", high: "високе" } as const;
const LEVEL_OPACITY = { low: 0.35, medium: 0.7, high: 1 } as const;
const SEASONS = [
  { key: "autumn", label: "осінь", color: "bg-autumn" },
  { key: "spring", label: "весна", color: "bg-spring" },
  { key: "summer", label: "літо", color: "bg-summer" },
] as const;

function LoadDots({ levels }: { levels: PlanResponse["load_levels"] }) {
  const summary = SEASONS.map((s) => `${s.label} ${LEVEL_LABEL[levels[s.key] ?? "medium"]}`).join(
    ", ",
  );
  return (
    <span role="img" aria-label={`Навантаження: ${summary}`} className="inline-flex gap-1">
      {SEASONS.map((s, index) => (
        <i
          key={s.key}
          className={`cell-in block size-2.5 rounded-full ${s.color}`}
          style={
            { opacity: LEVEL_OPACITY[levels[s.key] ?? "medium"], "--i": index * 8 } as CSSProperties
          }
        />
      ))}
    </span>
  );
}

function deleteMessage(error: ApiError): string {
  if (error.code === "PLAN_NOT_DELETABLE") return "Видаляти можна лише чернетки";
  if (error.status === 403 || error.status === 404) return "План не знайдено";
  return error.message;
}

export function PlansPage({ mode }: { mode: "all" | "saved" }) {
  return <PlansList key={mode} mode={mode} />;
}

function PlansList({ mode }: { mode: "all" | "saved" }) {
  const me = useMe();
  const student = me.data?.student;
  const canCreate = student?.can_create_plan === true;
  const [page, setPage] = useState(1);
  const plans = usePlans(mode === "saved" ? "draft" : undefined, page);
  const remove = useDeletePlan();
  const [target, setTarget] = useState<PlanResponse | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const groups = useMemo(() => groupPlansByCourse(plans.data?.plans ?? []), [plans.data]);
  const total = plans.data?.pagination.total ?? 0;
  const lastPage = Math.max(1, Math.ceil(total / PLANS_PAGE_SIZE));
  if (plans.data && page > lastPage) setPage(lastPage);

  function confirmDelete() {
    if (!target) return;
    remove.mutate(target.id, {
      onSuccess: () => {
        toast.success("План видалено");
        setTarget(null);
      },
      onError: (error) => {
        setNotice(deleteMessage(error));
        setTarget(null);
      },
    });
  }

  let content;
  if (plans.isPending) {
    content = <TableSkeleton />;
  } else if (plans.isError) {
    const error = plans.error;
    content = (
      <div role="alert" className="rounded-2xl bg-bad-bg p-5 text-bad">
        <p>{error instanceof ApiError ? error.message : "Не вдалося завантажити плани"}</p>
        {error instanceof ApiError && error.requestId && (
          <p className="mt-1 text-sm">Код помилки: {error.requestId}</p>
        )}
      </div>
    );
  } else if (groups.length === 0) {
    content = (
      <EmptyState
        icon={<Compass className="size-5" strokeWidth={1.75} />}
        title="У вас ще немає планів"
        description={
          canCreate
            ? "Створіть перший план вибіркових дисциплін на рік."
            : me.data
              ? student?.course_year === 1
                ? FIRST_YEAR_PLAN_NOTICE
                : PLAN_PROFILE_REQUIRED
              : undefined
        }
        action={
          canCreate ? (
            <Link to="/path/create" className={`${linkButtonClass} inline-flex items-center gap-1.5`}>
              <Plus aria-hidden="true" className="size-4" strokeWidth={2} />
              Створити план
            </Link>
          ) : undefined
        }
      />
    );
  } else {
    content = (
      <Card className="relative overflow-x-auto p-2">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="text-[13px] text-ink-2">
              <th className="px-3.5 py-2.5 font-medium">План</th>
              <th className="px-3.5 py-2.5 font-medium">Навантаження</th>
              <th className="px-3.5 py-2.5 font-medium">Статус</th>
              <th className="px-3.5 py-2.5 text-right font-medium">Кредити</th>
              <th className="px-3.5 py-2.5 text-right font-medium">Вільний вибір</th>
              <th className="px-3.5 py-2.5" />
            </tr>
          </thead>
          <tbody>
            {groups.flatMap((group) => [
              <tr key={`h-${group.academic_year}`}>
                <th
                  colSpan={6}
                  scope="colgroup"
                  className="bg-paper px-3.5 py-2 text-[13px] font-semibold text-ink-2"
                >
                  {courseHeading(group)}
                </th>
              </tr>,
              ...group.plans.map((plan, row) => (
                <tr
                  key={plan.id}
                  data-testid={`plan-${plan.id}`}
                  className="rise border-b border-rule transition-colors duration-150 ease-out last:border-b-0 hover:bg-paper"
                  style={{ "--i": row + 1 } as CSSProperties}
                >
                  <td className="px-3.5 py-3">
                    <b className="font-semibold">
                      План {plan.academic_year}/{plan.academic_year + 1}
                    </b>
                    <small className="block text-[13px] text-ink-2">
                      створено {new Date(plan.created_at).toLocaleDateString("uk-UA")}
                    </small>
                  </td>
                  <td className="px-3.5 py-3">
                    <LoadDots levels={plan.load_levels} />
                  </td>
                  <td className="px-3.5 py-3">
                    <StatusBadge status={plan.status} />
                  </td>
                  <td className="px-3.5 py-3 text-right tabular-nums">
                    {formatCredits(plan.total_credits)}
                    {plan.items.some((item) => item.credits_complete === false) && (
                      <small className="block">неповні дані</small>
                    )}
                  </td>
                  <td className="px-3.5 py-3 text-right tabular-nums">
                    {formatCredits(plan.free_elective_credits)}
                  </td>
                  <td className="px-3.5 py-3">
                    <div className="flex justify-end gap-2">
                      <Link
                        to={`/path/plan/${plan.id}`}
                        className={linkGhostClass.replace("inline-block", "inline-flex items-center justify-center")}
                      >
                        Переглянути
                      </Link>
                      {plan.status === "draft" && canCreate && (
                        <>
                          <Link to={`/path/create?plan=${plan.id}`} className={linkButtonSmClass}>
                            Редагувати
                          </Link>
                          <Button
                            variant="danger"
                            size="sm"
                            onClick={() => {
                              setNotice(null);
                              setTarget(plan);
                            }}
                          >
                            Видалити
                          </Button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              )),
            ])}
          </tbody>
        </table>
      </Card>
    );
  }

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-[22px]">
          {mode === "saved" ? "Збережені плани" : "Індивідуальні плани"}
        </h1>
        <div className="flex gap-2.5">
          {canCreate && (
            <Link to="/path/create" className={linkButtonClass}>
              Новий план
            </Link>
          )}
        </div>
      </div>
      {notice && (
        <p role="alert" className="rounded-[10px] bg-bad-bg px-4 py-3 text-bad">
          {notice}
        </p>
      )}
      {content}
      <Pagination page={page} pageSize={PLANS_PAGE_SIZE} total={total} onPage={setPage} />
      <ConfirmDialog
        open={target !== null}
        title="Видалити план?"
        description={
          target
            ? `План ${target.academic_year}/${target.academic_year + 1} буде видалено без можливості відновлення.`
            : undefined
        }
        confirmLabel="Видалити"
        busy={remove.isPending}
        onConfirm={confirmDelete}
        onCancel={() => setTarget(null)}
      />
    </div>
  );
}
