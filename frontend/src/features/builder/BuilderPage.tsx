import { useSession } from "../../auth/session";
// Використання ШІ: Codex узгодив вибір актуального плану та збереження AI-пропозицій (#293). Перевірка — Vitest.
// Використання ШІ: Codex підключив серверну перевірку заміни; перевірка: Vitest.
// Використання ШІ: Codex виправив #220; перевірка: регресії Vitest, ESLint і TypeScript.
// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: page.test.tsx.
// Codex додав мобільну навігацію. Перевірка — браузер.
// Codex додав генерацію плану та заміну дисциплін. Перевірка: Vitest і Chromium.
// Codex узгодив дії з доступністю конструктора. Перевірка — фронтенд-тести.
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
import { useEffect, useMemo, useState } from "react";
import { CheckCircle2, FileText, RotateCcw, SlidersHorizontal, Sparkles } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { useConfig } from "../../api/config";
import { ApiError } from "../../api/errors";
import type { Discipline, PlanAlternative } from "../../api/types";
import { parsePlanId, planYearFromParam } from "../../lib/planParams";
import { trimesterKey, type Trimester } from "../../lib/trimester";
import { useSessionDraft } from "../../lib/useSessionDraft";
import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { BuilderSkeleton } from "../../ui/Skeleton";
import { Switch } from "../../ui/Switch";
import { linkGhostClass } from "../../ui/linkButton";
import { useDeaneryDocument, useDeaneryDocuments } from "../deanery/useDeanery";
import { usePreferences } from "../preferences/usePreferences";
import { hasValidDirectionCount } from "../preferences/preferences";
import { ConfirmDialog } from "../plans/ConfirmDialog";
import {
  FIRST_YEAR_PLAN_NOTICE,
  PLAN_PROFILE_REQUIRED,
  useAcademicHistory,
  useMe,
} from "../profile/useMe";
import { CatalogPanel } from "./CatalogPanel";
import { BuilderDnd, DroppableColumn } from "./dnd";
import { GenerationPanel } from "./GenerationPanel";
import {
  addDiscipline,
  blockMessage,
  canAdd,
  levelBlock,
  removeCourse,
  replaceWithAlternative,
  setLoad,
  trimesterOf,
  type BuilderPlan,
} from "./plan";
import { SummaryStrip } from "./SummaryStrip";
import { TrimesterColumn } from "./TrimesterColumn";
import { describeSaveError, type SaveErrors } from "./saveErrors";
import { usePlan, useSavePlan, useSubmitPlan, useValidatePlan } from "./useBuilderData";
import { usePlanGeneration } from "./usePlanGeneration";

const NO_ERRORS: SaveErrors = { itemErrors: {}, form: [] };

const EMPTY_PLAN: BuilderPlan = {
  academic_year: 2026,
  course: 3,
  load_levels: { autumn: "medium", spring: "medium", summer: "medium" },
  items: [],
};

function Notice({
  children,
  action,
}: {
  children: string;
  action?: { to: string; label: string };
}) {
  return (
    <div className="grid justify-items-start gap-3 rounded-2xl border border-rule bg-surface p-6">
      <p>{children}</p>
      {action && (
        <Link to={action.to} className={linkGhostClass}>
          {action.label}
        </Link>
      )}
    </div>
  );
}

export function BuilderPage() {
  const [params] = useSearchParams();
  const config = useConfig().data;
  const planId = parsePlanId(params.get("plan"));
  const planQuery = usePlan(planId);
  const year =
    planQuery.data?.academic_year ?? planYearFromParam(params.get("year"), config?.limits);

  const me = useMe();
  const prefs = usePreferences(year);
  // Використання ШІ: Codex підключив перевірку старих побажань перед AI-запуском (#289). Перевірка: Vitest.
  const readyPreferences = prefs.data?.updated_at && hasValidDirectionCount(prefs.data.direction_ids) ? prefs.data : null;
  const history = useAcademicHistory();
  const documents = useDeaneryDocuments(year);
  const newestDocument = [...(documents.data?.deanery_documents ?? [])].sort(
    (a, b) => b.uploaded_at.localeCompare(a.uploaded_at) || b.id - a.id,
  ).find((doc) => doc.parse_status === "parsed" || doc.normative_courses?.length);
  const document = useDeaneryDocument(newestDocument?.id ?? null);

  const student = me.data?.student ?? null;
  const auxiliary = [history, documents, ...(newestDocument ? [document] : [])];
  const auxiliaryReady = auxiliary.every((query) => !query.isPending && !query.isError);
  const aiEnabled =
    auxiliaryReady && config?.features.ai_generation === true && student?.can_create_plan === true;
  const generationUserId = useSession((state) => state.user?.id);
  const generation = usePlanGeneration(
    `${generationUserId ?? "anonymous"}:${year}`,
    aiEnabled && !!generationUserId,
  );
  const [pendingDraft, setPendingDraft] = useState<number | null>(null);
  const normative = document.data?.normative_courses ?? [];

  // Початковий стан: збережена чернетка або порожній план із навантаженням із побажань.
  const base = useMemo<BuilderPlan | null>(() => {
    if (!student?.can_create_plan || !student.course_year) return null;
    if (planId !== null) {
      const saved = planQuery.data;
      if (!saved) return null;
      return {
        academic_year: saved.academic_year,
        course: saved.course as 2 | 3 | 4,
        load_levels: {
          autumn: saved.load_levels.autumn ?? "medium",
          spring: saved.load_levels.spring ?? "medium",
          summer: saved.load_levels.summer ?? "medium",
        },
        allow_extended_credits: saved.course === 4 && saved.allow_extended_credits === true,
        items: saved.items,
      };
    }
    if (!prefs.data) return null;
    const levels = prefs.data.load_levels;
    return {
      academic_year: year,
      course: student.course_year as 2 | 3 | 4,
      load_levels: {
        autumn: levels.autumn ?? "medium",
        spring: levels.spring ?? "medium",
        summer: levels.summer ?? "medium",
      },
      items: [],
    };
  }, [student, planId, planQuery.data, prefs.data, year]);

  const [draft, setDraft] = useSessionDraft<BuilderPlan>(`plan:${planId ?? `new:${year}`}`);
  const [undoStack, setUndoStack] = useState<BuilderPlan[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const plan = base && (draft ?? base);
  const validation = useValidatePlan(plan ?? EMPTY_PLAN);
  // Години на тиждень по триместрах (вибрані плюс нормативні) з останньої перевірки сервера
  const knownHours: Partial<Record<Trimester, number>> = {};
  for (const tri of [1, 2, 3] as Trimester[]) {
    const known = validation.data?.summary.workload_by_trimester?.[String(tri)]?.known_weekly_hours;
    if (known !== undefined) knownHours[tri] = known;
  }

  const navigate = useNavigate();
  const [, setSearchParams] = useSearchParams();
  const save = useSavePlan();
  const submit = useSubmitPlan();
  const [saved, setSaved] = useState<{ id: number; at: string } | null>(null);
  const savedAt = saved?.id === planId ? saved.at : null;
  const [errors, setErrors] = useState<SaveErrors>(NO_ERRORS);
  const [confirmOpen, setConfirmOpen] = useState(false);
  // Перевірки плану показуємо лише після спроби зберегти чи подати, а не при кожному додаванні дисципліни.
  const [checked, setChecked] = useState(false);

  // Незбережені зміни: порівнюємо з тим, що збережено востаннє (або з завантаженою чернеткою).
  const dirty = plan !== null && draft !== null && JSON.stringify(draft) !== JSON.stringify(base);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  // Використання ШІ: Codex додав дисципліни з архівних PDF до пройдених. Перевірка: Vitest.
  const completedRecords = (history.data?.years ?? [])
    .flatMap((y) => y.records)
    .filter((record) => record.source !== "deanery_document" || record.academic_year < year);
  const takenIds = completedRecords
    .map((record) => record.course_id)
    .filter((id): id is number => id !== null);
  const takenTerms = completedRecords
    .filter((record) => record.course_id != null)
    .map((record) => ({
      course_id: record.course_id!,
      academic_year: record.academic_year,
      trimester: record.trimester,
    }));
  const normativeIds = normative
    .map((course) => course.course_id)
    .filter((id): id is number => id !== null);

  if (me.isError) return <Notice>Не вдалося завантажити профіль. Оновіть сторінку.</Notice>;
  if (!me.data) {
    return <BuilderSkeleton />;
  }
  if (!student?.can_create_plan) {
    return (
      <Notice
        action={
          student?.course_year === 1
            ? { to: "/", label: "До профілю" }
            : { to: "/path/saved", label: "Збережені плани" }
        }
      >
        {student?.course_year === 1 ? FIRST_YEAR_PLAN_NOTICE : PLAN_PROFILE_REQUIRED}
      </Notice>
    );
  }
  if (!auxiliaryReady) {
    return (
      <div
        role={auxiliary.some((query) => query.isError) ? "alert" : "status"}
        className="grid gap-3"
      >
        <p>
          {auxiliary.some((query) => query.isError)
            ? "Не вдалося завантажити дані для перевірки плану"
            : "Завантаження даних для перевірки плану…"}
        </p>
        {auxiliary.some((query) => query.isError) && (
          <Button
            onClick={() => {
              void Promise.all(
                auxiliary.filter((query) => query.isError).map((query) => query.refetch()),
              );
            }}
          >
            Повторити
          </Button>
        )}
      </div>
    );
  }
  if (planId !== null && planQuery.isError) {
    const error = planQuery.error;
    const missing = error instanceof ApiError && (error.status === 404 || error.status === 403);
    return (
      <Notice action={{ to: "/path/saved", label: "Збережені плани" }}>
        {missing
          ? "План не знайдено"
          : error instanceof ApiError
            ? error.message
            : "Не вдалося завантажити план"}
      </Notice>
    );
  }
  if (planQuery.data && planQuery.data.status !== "draft") {
    return (
      <Notice action={{ to: "/path/saved", label: "Збережені плани" }}>
        Редагувати можна лише чернетку
      </Notice>
    );
  }
  if (!plan && prefs.isError) {
    return <Notice>Не вдалося завантажити побажання. Оновіть сторінку.</Notice>;
  }
  if (!plan) {
    return <BuilderSkeleton />;
  }

  function edit(next: BuilderPlan) {
    if (busy) return;
    if (plan) setUndoStack((stack) => [...stack.slice(-19), plan]);
    setDraft(next);
    setSaved(null);
    setErrors(NO_ERRORS);
    setChecked(false);
  }

  function undo() {
    if (busy || undoStack.length === 0) return;
    const prev = undoStack[undoStack.length - 1];
    if (!prev) return;
    setUndoStack((stack) => stack.slice(0, -1));
    setDraft(prev);
    setErrors(NO_ERRORS);
    setChecked(false);
  }

  function handleAdd(discipline: Discipline) {
    const check = canAdd(plan!, discipline);
    if (!check.ok) {
      setNotice(blockMessage(check.reason));
      return;
    }
    // Обраний рівень навантаження є стелею годин (на 4 курсі рівні рахує сервер)
    const overLevel = student?.load_levels_mode === "auto" ? null : levelBlock(plan!, discipline, knownHours);
    if (overLevel) {
      setNotice(overLevel);
      return;
    }
    setNotice(null);
    edit(addDiscipline(plan!, discipline));
  }

  async function handleAlternative(courseId: number, alternative: PlanAlternative) {
    if (busy) return;
    if (dirty) {
      setNotice("Спершу збережіть поточні зміни плану.");
      return;
    }
    if (takenIds.includes(alternative.course_id) || normativeIds.includes(alternative.course_id)) {
      setNotice("Ця дисципліна вже є в академічній історії або в документі деканату.");
      return;
    }
    const next = replaceWithAlternative(plan!, courseId, alternative);
    if (next === plan) {
      setNotice("Ця заміна недоступна. Перевірте триместр і дисципліни в плані.");
      return;
    }
    if (planId === null) {
      setNotice("Спершу збережіть план.");
      return;
    }
    try {
      await save.mutateAsync({ id: planId, plan: next, saveDraft: false });
      setDraft(null);
      setErrors(NO_ERRORS);
      setChecked(false);
      setNotice(null);
    } catch (error) {
      setErrors(describeSaveError(error as ApiError, next.items));
      setNotice("Не вдалося застосувати заміну. Перевірте актуальність дисципліни.");
    }
  }

  function openGeneratedDraft(id: number) {
    setPendingDraft(null);
    setErrors(NO_ERRORS);
    setChecked(false);
    setNotice(null);
    navigate(`/path/create?year=${year}&plan=${id}`);
  }

  /** Зберігає чернетку: новий план це POST, наявний це PUT. Повертає id або null, якщо збереження не вдалось. */
  async function persist(): Promise<number | null> {
    try {
      const saved = await save.mutateAsync({ id: planId, plan: plan! });
      setDraft(null);
      setSaved({
        id: saved.id,
        at: new Date().toLocaleTimeString("uk-UA", { hour: "2-digit", minute: "2-digit" }),
      });
      setErrors(NO_ERRORS);
      if (planId !== saved.id) {
        setSearchParams({ year: String(year), plan: String(saved.id) }, { replace: true });
      }
      return saved.id;
    } catch (error) {
      setErrors(describeSaveError(error as ApiError, plan!.items));
      return null;
    }
  }

  async function confirmSubmit() {
    setConfirmOpen(false);
    const id = dirty || planId === null ? await persist() : planId;
    if (id === null) return;
    try {
      await submit.mutateAsync(id);
      toast.success("План зроблено актуальним");
      navigate("/path/plan");
    } catch (error) {
      setErrors(describeSaveError(error as ApiError, plan!.items));
    }
  }

  const busy = save.isPending || submit.isPending;
  const empty = plan.items.length === 0;
  const programCreditWarning = validation.data?.warnings.find(
    (warning) => warning.code === "PROGRAM_CREDITS_BELOW_TARGET",
  );
  const workloadNotice = validation.data
    ? validation.data.summary.workload_complete
      ? null
      : "Перевірка навантаження неповна. Перегляньте дані дисциплін і документа деканату."
    : "Попередня перевірка ще не завершилася. Сервер перевірить план під час підтвердження.";
  const selectionDescription = [
    "Кредити цього плану враховуватимуться в прогнозах наступних років. Після вибору план буде доступний лише для перегляду.",
    workloadNotice,
    programCreditWarning?.message,
  ].filter(Boolean).join(" ");

  const loadLocked = student.load_levels_mode === "auto";
  const normativeCredits = normative.reduce((sum, course) => sum + course.credits, 0);

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="flex flex-wrap items-center gap-3 font-display text-[22px]">
          План на {plan.academic_year}/{plan.academic_year + 1}
          <Badge tone="neutral">{planId !== null ? "Чернетка" : "Новий план"}</Badge>
          {dirty && (
            <Badge tone="warn">
              Є незбережені зміни
            </Badge>
          )}
        </h1>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to={`/path/documents?year=${year}`}
            className={`${linkGhostClass} inline-flex items-center gap-1.5`}
          >
            {newestDocument ? (
              <CheckCircle2 aria-hidden="true" className="size-3.5 text-ok" strokeWidth={2} />
            ) : (
              <FileText aria-hidden="true" className="size-3.5 text-ink-2" strokeWidth={1.75} />
            )}
            Документ деканату
          </Link>
          <Link
            to={`/path/create/preferences?year=${year}`}
            className={`${linkGhostClass} inline-flex items-center gap-1.5`}
          >
            {readyPreferences ? (
              <CheckCircle2 aria-hidden="true" className="size-3.5 text-ok" strokeWidth={2} />
            ) : (
              <SlidersHorizontal aria-hidden="true" className="size-3.5 text-ink-2" strokeWidth={1.75} />
            )}
            Побажання
          </Link>
          {undoStack.length > 0 && (
            <Button
              variant="ghost"
              size="sm"
              disabled={busy}
              leadingIcon={<RotateCcw className="size-3.5" strokeWidth={1.75} />}
              onClick={undo}
            >
              Скасувати
            </Button>
          )}
          {aiEnabled && (
            <Button
              variant="ghost"
              leadingIcon={<Sparkles className="size-4 text-cobalt" strokeWidth={1.75} />}
              disabled={
                prefs.isPending ||
                prefs.isError ||
                generation.starting ||
                generation.generation?.status === "pending"
              }
              onClick={() => {
                if (readyPreferences) generation.launch(readyPreferences);
                else navigate(`/path/create/preferences?year=${year}`);
              }}
            >
              Згенерувати план з ШІ
            </Button>
          )}
          <Button
            variant="ghost"
            disabled={empty || busy}
            onClick={() => {
              setChecked(true);
              void persist();
            }}
          >
            Зберегти чернетку
          </Button>
          <Button
            disabled={empty || busy}
            onClick={() => {
              setChecked(true);
              setConfirmOpen(true);
            }}
          >
            Зробити актуальним
          </Button>
          <a href="#builder-catalog" className={`${linkGhostClass} lg:hidden`}>
            До каталогу дисциплін
          </a>
        </div>
      </div>
      <div className={busy || (savedAt && !dirty) ? "text-sm" : "sr-only"} aria-live="polite">
        {busy && (
          <p role="status" className="text-ink-2">
            Зберігається…
          </p>
        )}
        {!busy && savedAt && !dirty && (
          <p role="status" className="rise text-ok">
            Збережено о {savedAt}
          </p>
        )}
      </div>
      {documents.isSuccess && document.data?.parse_status !== "parsed" && (
        <p role="status">
          Для плану потрібні документи деканату за всі курси. Завантажте їх у розділі «Документ
          деканату»: без них сервер не збереже й не подасть план.
        </p>
      )}
      {errors.form.length > 0 && (
        <ul role="alert" className="grid gap-1 rounded-[10px] bg-bad-bg px-4 py-3 text-bad">
          {errors.form.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      )}

      {aiEnabled && (
        <GenerationPanel
          task={generation}
          onOpen={(id) => {
            if (dirty) setPendingDraft(id);
            else openGeneratedDraft(id);
          }}
        />
      )}

      <SummaryStrip
        plan={plan}
        validation={validation.data}
        credits={student.credits}
        normativeCredits={normativeCredits}
        showIssues={checked}
      />
      {plan.course === 4 && (
        <div className="rounded-2xl border border-rule bg-surface p-4">
          <Switch
            checked={plan.allow_extended_credits === true}
            onChange={(allowed) => edit({ ...plan, allow_extended_credits: allowed })}
            label="Деканат дозволив до 62,5 кр."
            description="На 4 курсі за замовчуванням доступно 60 кредитів на рік. Вмикайте, лише якщо деканат дозволив більше, максимум 62,5."
            disabled={busy}
          />
        </div>
      )}
      {notice && (
        <p role="status" className="rounded-[10px] bg-warn-bg px-4 py-2.5 text-warn">
          {notice}
        </p>
      )}

      <BuilderDnd onDropDiscipline={handleAdd}>
        <div className="grid items-start gap-4 lg:grid-cols-[1fr_360px]">
          <div className="grid min-w-0 gap-3 md:grid-cols-3">
            <h2
              id="builder-trimesters"
              tabIndex={-1}
              className="scroll-mt-20 font-display md:col-span-3 lg:sr-only"
            >
              Триместри плану
            </h2>
            {([1, 2, 3] as Trimester[]).map((trimester) => (
              <DroppableColumn key={trimester} trimester={trimester}>
                {(hint) => (
                  <TrimesterColumn
                    trimester={trimester}
                    items={plan.items.filter((item) => trimesterOf(item) === trimester)}
                    normative={normative.filter((course) => course.trimester === trimester)}
                    load={plan.load_levels[trimesterKey(trimester)]}
                    loadLocked={loadLocked}
                    knownHours={knownHours[trimester]}
                    onLoadChange={(level) => edit(setLoad(plan, trimesterKey(trimester), level))}
                    onRemove={(courseId) => edit(removeCourse(plan, courseId))}
                    onAlternative={handleAlternative}
                    itemErrors={errors.itemErrors}
                    dropHint={hint}
                  />
                )}
              </DroppableColumn>
            ))}
          </div>
          <CatalogPanel
            plan={plan}
            normativeIds={normativeIds}
            takenIds={takenIds}
            takenTerms={takenTerms}
            onAdd={handleAdd}
            draggable
          />
        </div>
      </BuilderDnd>

      <ConfirmDialog
        open={pendingDraft !== null}
        title="Відкрити нову чернетку?"
        description="У поточному плані є незбережені зміни. Ви зможете повернутися до них у цій вкладці."
        confirmLabel="Відкрити чернетку"
        variant="primary"
        onConfirm={() => {
          if (pendingDraft !== null) openGeneratedDraft(pendingDraft);
        }}
        onCancel={() => setPendingDraft(null)}
      />
      <ConfirmDialog
        open={confirmOpen}
        title="Зробити план актуальним?"
        description={selectionDescription}
        confirmLabel="Зробити актуальним"
        variant="primary"
        busy={busy || (plan.course === 4 && validation.isPending)}
        onConfirm={() => void confirmSubmit()}
        onCancel={() => setConfirmOpen(false)}
      />
    </div>
  );
}
// Використання ШІ: Codex додав серверне попередження про недобір 240 ECTS до діалогу подання (#288); перевірка: Vitest і typecheck.
