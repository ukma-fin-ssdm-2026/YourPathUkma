// Використання ШІ: спільний вибір спеціальності з каталогу САЗ (Antigravity, Gemini 4 Hydrogen). Перевірка: Vitest.
import { useSpecialties } from "./useMe";

interface SpecialtyFieldProps {
  id?: string;
  value: string;
  onChange: (value: string) => void;
  currentValue?: string;
  className: string;
  ariaInvalid?: boolean;
}

export function SpecialtyField({
  id,
  value,
  onChange,
  currentValue,
  className,
  ariaInvalid,
}: SpecialtyFieldProps) {
  const specialties = useSpecialties();
  const list = specialties.data?.specialties ?? [];

  if (specialties.isError || (specialties.isSuccess && list.length === 0)) {
    return (
      <input
        id={id}
        className={className}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-invalid={ariaInvalid}
      />
    );
  }

  const options =
    currentValue && !list.includes(currentValue) ? [currentValue, ...list] : list;

  return (
    <select
      id={id}
      className={className}
      value={value}
      disabled={specialties.isPending}
      onChange={(event) => onChange(event.target.value)}
      aria-invalid={ariaInvalid}
    >
      <option value="">
        {specialties.isPending ? "Завантаження програм…" : "Оберіть спеціальність"}
      </option>
      {options.map((name) => (
        <option key={name} value={name}>
          {name}
        </option>
      ))}
    </select>
  );
}
