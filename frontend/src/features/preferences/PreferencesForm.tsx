// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: form.test.tsx, instructors.test.tsx.
// Використання ШІ: Codex заблокував списки викладачів під час збереження (#324); перевірка: Vitest.
// Codex вніс зміни для issue #221. Перевірка: фронтенд-тести й лінтер.
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { useConfig } from "../../api/config";
import { fieldErrors } from "../../api/errors";
import type { Instructor } from "../../api/types";
import { formatCredits } from "../../lib/credits";
import { useSessionDraft } from "../../lib/useSessionDraft";
import { Button } from "../../ui/Button";
import { Card } from "../../ui/Card";
import { Switch } from "../../ui/Switch";
import { useDirections } from "../catalog/useDisciplines";
import { useCertificatePrograms } from "../certificates/useCertificates";
import { useMe } from "../profile/useMe";
import { CertificateProgramField } from "./CertificateProgramField";
import { DirectionsField } from "./DirectionsField";
import { InstructorPicker } from "./InstructorPicker";
import { LoadField } from "./LoadField";
import { hasValidDirectionCount, moveInstructor, toggleDirection } from "./preferences";
import {
  useInstructorNames,
  usePreferences,
  useSavePreferences,
  type PreferencesInput,
} from "./usePreferences";

export function PreferencesForm({ year }: { year: number }) {
  const prefs = usePreferences(year);
  const directions = useDirections();
  const me = useMe();
  const config = useConfig();
  const certificatesEnabled = config.data?.features.certificate_programs === true;
  const certificatePrograms = useCertificatePrograms(certificatesEnabled);
  const save = useSavePreferences(year);

  // Чернетка з'являється після першої правки; до того показуємо збережене з сервера.
  const [draft, setDraft] = useSessionDraft<PreferencesInput>(`preferences:${year}`);
  const [saved, setSaved] = useState(false);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [formErrors, setFormErrors] = useState<string[]>([]);
  // Результати пошуку доступні одразу, поки довідник підтягує імена збережених викладачів.
  const [found, setFound] = useState<Map<number, string>>(new Map());
  const value = draft ?? prefs.data;
  const directoryNames = useInstructorNames(
    [...(value?.preferred_instructor_ids ?? []), ...(value?.unwanted_instructor_ids ?? [])].filter(
      (id) => !found.has(id),
    ),
  );
  const names = useMemo(() => new Map([...directoryNames, ...found]), [directoryNames, found]);

  if (prefs.isError) {
    return (
      <p role="alert" className="text-bad">
        Не вдалося завантажити побажання. Оновіть сторінку.
      </p>
    );
  }
  if (!value) {
    return (
      <p role="status" className="text-ink-2">
        Завантаження…
      </p>
    );
  }

  function edit(change: (current: PreferencesInput) => PreferencesInput) {
    if (save.isPending) return;
    setDraft(change(value!));
    setSaved(false);
  }

  function addInstructor(to: "preferred" | "unwanted", instructor: Instructor) {
    setFound((current) => new Map(current).set(instructor.id, instructor.full_name));
    edit((c) => ({ ...c, ...moveInstructor(c, instructor.id, to) }));
  }

  function submit() {
    setFields({});
    setFormErrors([]);
    save.mutate(value!, {
      onSuccess: () => {
        setDraft(null);
        setSaved(true);
        toast.success("Побажання збережено");
      },
      onError: (error) => {
        const parsed = fieldErrors(error.details);
        setFields(parsed.fields);
        setFormErrors(error.details.length === 0 ? [error.message] : parsed.form);
      },
    });
  }

  const levels = config.data?.load_levels;
  const hint = levels
    ? `Низьке — до ${levels.low.max_hours_per_week} годин на тиждень, середнє — ${levels.medium.min_hours_per_week}–${levels.medium.max_hours_per_week}, високе — ${levels.high.min_hours_per_week}–${levels.high.max_hours_per_week}.`
    : undefined;
  const credits = me.data?.student?.credits;
  // Використання ШІ: Codex узгодив валідацію та залишок кредитів із сервером (#289). Перевірка: Vitest.
  const freeLeft = credits ? Math.max(0, credits.free_choice_limit - credits.free_choice_used) : null;
  const certificatesOn = config.data?.features.certificate_programs === true;

  return (
    <div className="grid gap-4">
      <Card>
        <DirectionsField
          directions={directions.data?.directions ?? []}
          value={value.direction_ids}
          error={fields.direction_ids}
          onToggle={(id) =>
            edit((c) => ({ ...c, direction_ids: toggleDirection(c.direction_ids, id) }))
          }
        />
      </Card>
      <Card>
        <LoadField
          value={value.load_levels}
          locked={me.data?.student?.load_levels_mode === "auto"}
          hint={hint}
          onChange={(season, level) =>
            edit((c) => ({ ...c, load_levels: { ...c.load_levels, [season]: level } }))
          }
        />
      </Card>
      <Card className="grid gap-3">
        <h2 className="font-display text-base">Викладачі</h2>
        <p className="text-ink-2">Список небажаних бачите лише ви.</p>
        {fields.preferred_instructor_ids && (
          <p role="alert" className="text-sm text-bad">
            {fields.preferred_instructor_ids}
          </p>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <InstructorPicker
            disabled={save.isPending}
            title="Бажані викладачі"
            searchLabel="Знайти викладача (бажані)"
            selectedIds={value.preferred_instructor_ids}
            otherIds={value.unwanted_instructor_ids}
            names={names}
            onAdd={(instructor) => addInstructor("preferred", instructor)}
            onRemove={(id) => edit((c) => ({ ...c, ...moveInstructor(c, id, null) }))}
          />
          <InstructorPicker
            disabled={save.isPending}
            title="Небажані викладачі"
            searchLabel="Знайти викладача (небажані)"
            selectedIds={value.unwanted_instructor_ids}
            otherIds={value.preferred_instructor_ids}
            names={names}
            onAdd={(instructor) => addInstructor("unwanted", instructor)}
            onRemove={(id) => edit((c) => ({ ...c, ...moveInstructor(c, id, null) }))}
          />
        </div>
      </Card>
      <Card className="divide-y divide-rule">
        <Switch
          label="Дозволити вільний вибір"
          description={
            freeLeft === null
              ? undefined
              : `Лишилось ${formatCredits(freeLeft)} з ${formatCredits(credits!.free_choice_limit)} кредитів на весь час навчання`
          }
          checked={value.include_free_electives}
          onChange={(checked) => edit((c) => ({ ...c, include_free_electives: checked }))}
        />
        <Switch
          label="Підібрати сертифікатну програму"
          description="Вмикається разом з AI-генерацією"
          badge={certificatesOn ? undefined : "незабаром"}
          checked={value.wants_certificate}
          disabled={!certificatesOn}
          onChange={(checked) =>
            edit((c) => ({
              ...c,
              wants_certificate: checked,
              certificate_program_id: checked ? c.certificate_program_id : null,
            }))
          }
        />
        {certificatesOn && value.wants_certificate && (
          <>
            {certificatePrograms.isError && (
              <p role="alert" className="py-3 text-bad">
                Не вдалося завантажити сертифікатні програми.
              </p>
            )}
            <CertificateProgramField
              programs={certificatePrograms.data ?? []}
              value={value.certificate_program_id}
              error={fields.certificate_program_id}
              disabled={save.isPending}
              onChange={(id) => edit((c) => ({ ...c, certificate_program_id: id }))}
            />
          </>
        )}
      </Card>
      {formErrors.map((message) => (
        <p key={message} role="alert" className="rounded-[10px] bg-bad-bg px-4 py-3 text-bad">
          {message}
        </p>
      ))}
      <div className="flex items-center gap-4">
        <Button disabled={save.isPending || !hasValidDirectionCount(value.direction_ids)} onClick={submit}>
          Зберегти побажання
        </Button>
        {saved && (
          <p role="status" className="text-ok">
            Побажання збережено
          </p>
        )}
      </div>
    </div>
  );
}
