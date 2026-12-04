// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: AppLayout.test.tsx.
// Пункт «Сертифікати» додано за допомогою Claude Code (#321): показується, лише коли функцію ввімкнено.
import type { UserRole } from "../api/types";

export type Role = UserRole;

export const NAV_ITEMS: {
  to: string;
  label: string;
  adminOnly?: boolean;
  certificatesOnly?: boolean;
}[] = [
  { to: "/", label: "Профіль" },
  { to: "/path/plan", label: "Науковий шлях" },
  { to: "/catalog", label: "Каталог дисциплін" },
  { to: "/certificates", label: "Сертифікати", certificatesOnly: true },
  { to: "/admin", label: "Адмінка", adminOnly: true },
];
