// Використання ШІ: файл створено за допомогою Antigravity (Google DeepMind). Перевірка: npm run typecheck, lint.
import { useEffect, useState } from "react";
import { Monitor, Moon, Sun } from "lucide-react";

type Theme = "system" | "light" | "dark";

const STORAGE_KEY = "yourpath-theme";
const ORDER: Theme[] = ["system", "light", "dark"];
const LABELS: Record<Theme, string> = {
  system: "Тема: системна",
  light: "Тема: світла",
  dark: "Тема: темна",
};

function readInitialTheme(): Theme {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw === "light" || raw === "dark" || raw === "system") return raw;
  } catch {
    // Ігноруємо, якщо localStorage недоступний.
  }
  return "system";
}

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(readInitialTheme);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") {
      root.removeAttribute("data-theme");
    } else {
      root.setAttribute("data-theme", theme);
    }
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Ігноруємо помилку сховища.
    }
  }, [theme]);

  const next = ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length] ?? "system";
  const Icon = theme === "light" ? Sun : theme === "dark" ? Moon : Monitor;

  return (
    <button
      type="button"
      onClick={() => setTheme(next)}
      title={LABELS[theme]}
      aria-label={`${LABELS[theme]}. Натисніть, щоб перемкнути`}
      className="grid size-8 shrink-0 cursor-pointer place-items-center rounded-lg border border-rule bg-paper text-ink-2 transition-[transform,color,border-color] duration-150 ease-out hover:border-cobalt/50 hover:text-ink active:scale-[.95] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt"
    >
      <Icon aria-hidden="true" className="size-4" strokeWidth={1.75} />
    </button>
  );
}
