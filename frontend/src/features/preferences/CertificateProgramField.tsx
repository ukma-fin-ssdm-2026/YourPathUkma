// Використання ШІ: файл створено за допомогою Claude Code (Anthropic) для issue #321. Перевірка: certificates.test.tsx.
import { Link } from "react-router";
import type { CertificateProgram } from "../../api/types";

/** Вибір конкретної програми. Недоступні програми показуємо, але вибрати їх не можна. */
export function CertificateProgramField({
  programs,
  value,
  error,
  disabled,
  onChange,
}: {
  programs: CertificateProgram[];
  value: number | null;
  error?: string;
  disabled?: boolean;
  onChange: (id: number | null) => void;
}) {
  const selected = programs.find((program) => program.id === value);
  const stale = value !== null && (!selected || selected.availability !== "AVAILABLE");
  return (
    <fieldset className="grid gap-2 py-3" disabled={disabled}>
      <legend className="font-semibold">Сертифікатна програма</legend>
      {stale && (
        <p role="alert" className="text-sm text-warn">
          Збережена програма більше недоступна. Оберіть іншу або зніміть вибір.
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-bad">
          {error}
        </p>
      )}
      {programs.length === 0 && <p className="text-ink-2">Доступних програм поки немає.</p>}
      <div className="grid gap-1.5">
        {programs.map((program) => {
          const available = program.availability === "AVAILABLE";
          return (
            <label
              key={program.id}
              className={`flex items-center gap-2 ${available ? "" : "text-ink-2"}`}
            >
              <input
                type="radio"
                name="certificate_program_id"
                checked={value === program.id}
                disabled={!available}
                onChange={() => onChange(program.id)}
                className="size-4 accent-cobalt focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
              />
              <span className="break-words">
                {program.title}
                {!available && " — недоступна цього року"}
              </span>
              <Link to={`/certificates/${program.id}`} className="ml-auto text-sm text-cobalt underline">
                Деталі
              </Link>
            </label>
          );
        })}
      </div>
      {value !== null && (
        <button
          type="button"
          onClick={() => onChange(null)}
          className="self-start text-sm text-cobalt underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
        >
          Зняти вибір
        </button>
      )}
    </fieldset>
  );
}
