// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: view.test.tsx.
// Codex узгодив дії з доступністю конструктора. Перевірка — фронтенд-тести.
// Використання ШІ: Claude Code приховав експорт для чернетки й уточнив підпис статусу submitted. Перевірка: Vitest.
// Використання ШІ: Codex пояснив, як кредити актуального плану впливають на прогноз (#293). Перевірка — Vitest.
// Використання ШІ: Codex додав дію повернення актуального плану в чернетку (#356). Перевірка: Vitest.
import { useState, type CSSProperties } from "react";
import { ExternalLink, FileDown, Pencil } from "lucide-react";
import { Link, useParams } from "react-router";
import { useConfig } from "../../api/config";
import { ApiError } from "../../api/errors";
import type { LoadLevel, PlanResponse } from "../../api/types";
import { formatCredits } from "../../lib/credits";
import { trimesterKey, trimesterLabel, type Trimester } from "../../lib/trimester";
import { StatusBadge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { Card } from "../../ui/Card";
import { CountUp } from "../../ui/CountUp";
import { CreditCategoryBadge } from "../../ui/CreditCategoryBadge";
import { BuilderSkeleton } from "../../ui/Skeleton";
import { linkButtonClass, linkGhostClass } from "../../ui/linkButton";
import { usePlan, useWithdrawPlan } from "../builder/useBuilderData";
import { ConfirmDialog } from "../plans/ConfirmDialog";
import { useMe } from "../profile/useMe";
import { useExportPlan } from "./useExportPlan";

const STATUS_NOTE: Record<PlanResponse["status"], string> = {
  draft: "Чернетка: ще можна редагувати",
  submitted:
    "Актуальний план: кредити враховуються в прогнозах, експорт у PDF доступний. Затвердження деканатом відбувається поза застосунком",
  awaiting_deanery: "Очікує на затвердження деканатом",
  approved: "Затверджено деканатом",
};

const LEVEL_LABEL: Record<LoadLevel, string> = { low: "низьке", medium: "середнє", high: "високе" };

function NotFound() {
  return (
    <Card className="grid justify-items-start gap-3">
      <p>План не знайдено</p>
      <Link to="/path/plan" className={linkGhostClass}>
        Індивідуальні плани
      </Link>
    </Card>
  );
}

function Metric({ title, value }: { title: string; value: number }) {
  return (
    <div className="p-4">
      <div className="text-[13px] text-ink-2">{title}</div>
      <div className="font-display text-xl">
        <CountUp value={value} />
      </div>
    </div>
  );
}

export function PlanViewPage() {
  const { id } = useParams();
  const planId = id && /^\d+$/.test(id) ? Number(id) : null;
  const query = usePlan(planId);
  const config = useConfig();
  const canEdit = useMe().data?.student?.can_create_plan === true;
  const exportPlan = useExportPlan();
  const withdrawPlan = useWithdrawPlan();
  const [withdrawOpen, setWithdrawOpen] = useState(false);

  if (planId === null) return <NotFound />;
  if (query.isError) {
    const error = query.error;
    if (error instanceof ApiError && (error.status === 404 || error.status === 403))
      return <NotFound />;
    return (
      <p role="alert" className="text-bad">
        {error instanceof ApiError ? error.message : "Не вдалося завантажити план"}
      </p>
    );
  }
  const plan = query.data;
  if (!plan) {
    return <BuilderSkeleton />;
  }

  const exportError = exportPlan.error;
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="flex flex-wrap items-center gap-3 font-display text-[22px]">
            План на {plan.academic_year}/{plan.academic_year + 1}
            <StatusBadge status={plan.status} />
          </h1>
          <p className="mt-1 text-ink-2">
            <span>
              {plan.status === "draft" && !canEdit ? "Чернетка" : STATUS_NOTE[plan.status]}
            </span>{" "}
            · створено {new Date(plan.created_at).toLocaleDateString("uk-UA")}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          {plan.status === "draft" && canEdit && (
            <Link
              to={`/path/create?plan=${plan.id}`}
              className={`${linkButtonClass} inline-flex items-center gap-1.5`}
            >
              <Pencil aria-hidden="true" className="size-3.5" strokeWidth={1.75} />
              Редагувати
            </Link>
          )}
          {plan.status === "submitted" && (
            <Button
              variant="ghost"
              loading={withdrawPlan.isPending}
              disabled={exportPlan.isPending}
              onClick={() => {
                withdrawPlan.reset();
                setWithdrawOpen(true);
              }}
            >
              Повернути в чернетку
            </Button>
          )}
          {config.data?.features.plan_export && plan.status !== "draft" && (
            <Button
              variant="ghost"
              loading={exportPlan.isPending}
              disabled={withdrawPlan.isPending}
              leadingIcon={<FileDown className="size-4" strokeWidth={1.75} />}
              onClick={() => exportPlan.mutate({ id: plan.id, academicYear: plan.academic_year })}
            >
              {exportPlan.isPending ? "Готуємо PDF…" : "Експорт PDF"}
            </Button>
          )}
          {config.data?.reviews_url && (
            <a
              href={config.data.reviews_url}
              target="_blank"
              rel="noopener noreferrer"
              className={`${linkGhostClass} inline-flex items-center gap-1.5`}
            >
              Почитати відгуки
              <ExternalLink aria-hidden="true" className="size-3.5" strokeWidth={1.75} />
            </a>
          )}
          <Link to="/path/plan" className={linkGhostClass}>
            До списку планів
          </Link>
        </div>
      </div>

      {withdrawPlan.error && (
        <p role="alert" className="rounded-[10px] bg-bad-bg px-4 py-3 text-bad">
          Не вдалося повернути план у чернетку. {withdrawPlan.error.message}
          {withdrawPlan.error.requestId && (
            <span className="block text-sm">Код помилки: {withdrawPlan.error.requestId}</span>
          )}
        </p>
      )}

      {exportError && plan.status !== "draft" && (
        <p role="alert" className="rounded-[10px] bg-bad-bg px-4 py-3 text-bad">
          Не вдалося підготувати PDF: {exportError.message}
          {exportError.requestId && (
            <span className="block text-sm">Код помилки: {exportError.requestId}</span>
          )}
        </p>
      )}

      {plan.items.some((item) => item.credits_complete === false) && (
        <p role="status">Підсумок неповний: кредити деяких семестрів невідомі.</p>
      )}
      <div className="grid divide-rule overflow-hidden rounded-2xl border border-rule bg-surface sm:grid-cols-3 sm:divide-x">
        <Metric title="Кредитів у плані" value={plan.total_credits + (plan.normative_courses ?? []).reduce((sum, row) => sum + row.credits, 0)} />
        <Metric title="Вільний вибір" value={plan.free_elective_credits} />
        <Metric title="Дисциплін" value={plan.items.length} />
      </div>

      <div className="grid gap-3 md:grid-cols-3">
        {([1, 2, 3] as Trimester[]).map((trimester) => {
          const items = plan.items.filter((item) => item.trimester === trimester);
          const normative = (plan.normative_courses ?? []).filter((row) => row.trimester === trimester);
          const subtotal = [...items, ...normative].reduce((sum, item) => sum + item.credits, 0);
          const level = plan.load_levels[trimesterKey(trimester)] ?? "medium";
          const accent =
            trimester === 1
              ? "border-t-autumn"
              : trimester === 2
                ? "border-t-spring"
                : "border-t-summer";
          return (
            <section
              key={trimester}
              aria-label={trimesterLabel(trimester)}
              className={`rise grid content-start gap-2 rounded-2xl border border-t-4 border-rule bg-surface p-3 ${accent}`}
              style={{ "--i": trimester } as CSSProperties}
            >
              <div className="flex items-baseline justify-between">
                <h2 className="font-display text-[15px]">{trimesterLabel(trimester)}</h2>
                <span className="text-[13px] text-ink-2">{formatCredits(subtotal)} кр.</span>
              </div>
              <p className="text-[13px] text-ink-2">Навантаження: {LEVEL_LABEL[level]}</p>
              {normative.length > 0 && (
                <ul className="grid gap-2">
                  {normative.map((row) => (
                    <li key={row.course_id ?? row.raw_title} className="flex justify-between gap-2 rounded-[10px] bg-paper px-3 py-2.5">
                      <span>{row.raw_title}<small className="block text-xs">Нормативна</small></span>
                      <b>{formatCredits(row.credits)}</b>
                    </li>
                  ))}
                </ul>
              )}
              {items.length === 0 && normative.length === 0 ? (
                <p className="rounded-[10px] border-[1.5px] border-dashed border-rule px-3 py-3.5 text-center text-[13px] text-ink-2">
                  Дисциплін немає
                </p>
              ) : (
                <ul className="grid gap-2">
                  {items.map((item) => (
                    <li
                      key={item.course_id}
                      className={
                        "flex items-start justify-between gap-2 rounded-[10px] bg-paper px-3 py-2.5 transition-[translate] duration-200 ease-out hover:-translate-y-0.5 " +
                        (item.is_free_elective ? "shadow-[inset_3px_0_0_var(--violet)]" : "")
                      }
                    >
                      <div className="min-w-0">
                        <span className="break-words font-medium">{item.title}</span>
                        {/* Використання ШІ: Codex показав збережену категорію плану (#289). Перевірка: Vitest. */}
                        <div>
                          <CreditCategoryBadge category={item.is_free_elective ? "free_choice" : "professional"} />
                        </div>
                      </div>
                      <b className="font-display text-sm">
                        {item.credits_complete === false
                          ? "Кредити невідомі"
                          : formatCredits(item.credits)}
                      </b>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          );
        })}
      </div>
      <ConfirmDialog
        open={withdrawOpen && plan.status === "submitted"}
        title="Повернути план у чернетку?"
        description="Кредити цього плану перестануть враховуватися в прогнозі. Ви зможете відредагувати його або вибрати інший план на цей рік."
        confirmLabel="Повернути в чернетку"
        variant="primary"
        onConfirm={() => {
          setWithdrawOpen(false);
          withdrawPlan.mutate(plan.id);
        }}
        onCancel={() => setWithdrawOpen(false)}
      />
    </div>
  );
}
