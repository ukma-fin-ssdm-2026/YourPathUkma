// Використання ШІ: файл створено за допомогою Claude (Anthropic), оновлено іконки й вигляд вкладок за допомогою Antigravity (Google DeepMind). Перевірка: plans.test.tsx.
// Codex узгодив дії з доступністю конструктора. Перевірка — фронтенд-тести.
import { Bookmark, FileText, Layers, PlusCircle } from "lucide-react";
import { NavLink, Outlet, useLocation } from "react-router";
import { useMe } from "../profile/useMe";

const TABS = [
  { to: "/path/plan", label: "Індивідуальні плани", icon: <Layers aria-hidden="true" className="size-3.5" strokeWidth={1.75} /> },
  { to: "/path/saved", label: "Збережені плани", icon: <Bookmark aria-hidden="true" className="size-3.5" strokeWidth={1.75} /> },
  { to: "/path/documents", label: "Документи деканату", icon: <FileText aria-hidden="true" className="size-3.5" strokeWidth={1.75} /> },
  { to: "/path/create", label: "Створити план", icon: <PlusCircle aria-hidden="true" className="size-3.5" strokeWidth={1.75} /> },
];

/** Підвкладки розділу «Науковий шлях». */
export function PathLayout() {
  const { pathname } = useLocation();
  const canCreate = useMe().data?.student?.can_create_plan === true;
  return (
    <div>
      <nav
        aria-label="Науковий шлях"
        className="mb-5 inline-flex flex-wrap gap-1 rounded-xl border border-rule bg-surface p-1"
      >
        {TABS.filter((tab) => tab.to !== "/path/create" || canCreate).map((tab) => (
          <NavLink
            key={tab.to}
            to={tab.to}
            end
            className={({ isActive }) =>
              "inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-sm font-medium transition-all duration-150 ease-out focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cobalt " +
              (isActive ? "bg-cobalt text-on-accent shadow-sm" : "text-ink-2 hover:bg-paper hover:text-ink")
            }
          >
            {tab.icon}
            {tab.label}
          </NavLink>
        ))}
      </nav>
      <div key={pathname} className="fade-in">
        <Outlet />
      </div>
    </div>
  );
}
