// Використання ШІ: файл створено за допомогою Claude (Anthropic), оновлено шапку та іконки за допомогою Antigravity (Google DeepMind). Перевірка: AppLayout.test.tsx.
// Codex виправив перенесення навігації та повного імені. Перевірка: AppLayout.test.tsx і браузер на різних ширинах.
import type { ReactNode } from "react";
import { Award, BookOpen, Compass, LogOut, Shield, User } from "lucide-react";
import { Link, NavLink, Outlet, useLocation } from "react-router";
import { Button } from "../ui/Button";
import { ThemeToggle } from "../ui/ThemeToggle";
import { initials } from "../lib/initials";
import { NAV_ITEMS, type Role } from "./nav";

const NAV_ICONS: Record<string, ReactNode> = {
  "/": <User aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.75} />,
  "/path/plan": <Compass aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.75} />,
  "/catalog": <BookOpen aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.75} />,
  "/certificates": <Award aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.75} />,
  "/admin": <Shield aria-hidden="true" className="size-4 shrink-0" strokeWidth={1.75} />,
};

export function AppLayout({
  role,
  userName,
  onSignOut,
  certificatesEnabled = false,
}: {
  role: Role;
  userName: string;
  onSignOut?: () => void;
  certificatesEnabled?: boolean;
}) {
  const { pathname } = useLocation();
  const items = NAV_ITEMS.filter(
    (item) =>
      (!item.adminOnly || role === "admin") && (!item.certificatesOnly || certificatesEnabled),
  );
  return (
    <div className="min-h-screen bg-paper text-ink">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-40 focus:rounded-lg focus:bg-surface focus:px-4 focus:py-2 focus:font-semibold focus:shadow-lg"
      >
        Перейти до вмісту
      </a>
      <header className="sticky top-0 z-30 border-b border-rule bg-surface/85 backdrop-blur-md">
        <div className="mx-auto grid max-w-[1160px] items-center gap-x-4 gap-y-1 px-4 py-2 sm:grid-cols-[auto_minmax(0,1fr)] sm:px-6 xl:grid-cols-[auto_minmax(0,1fr)_minmax(0,20rem)] xl:gap-x-5">
          <Link
            to="/"
            className="flex min-h-10 w-fit items-center gap-2.5 font-display text-[15px] font-semibold"
          >
            <span
              aria-hidden="true"
              className="grid size-6 shrink-0 grid-cols-2 gap-[2px] rounded-md bg-paper p-[3px] ring-1 ring-inset ring-rule"
            >
              <i className="rounded-[1px] bg-normative" />
              <i className="rounded-[1px] bg-cobalt" />
              <i className="rounded-[1px] bg-cobalt" />
              <i className="rounded-[1px] bg-violet" />
            </span>
            YourPath
          </Link>
          <nav
            aria-label="Основна навігація"
            className="row-start-3 flex min-w-0 flex-wrap items-center gap-x-1 sm:col-span-2 sm:row-start-2 xl:col-span-1 xl:col-start-2 xl:row-start-1"
          >
            {items.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                className={({ isActive }) =>
                  "flex min-h-11 shrink-0 items-center gap-1.5 whitespace-nowrap border-b-[3px] px-2.5 font-medium transition-colors duration-150 ease-out " +
                  "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-cobalt " +
                  (isActive
                    ? "border-cobalt text-ink"
                    : "border-transparent text-ink-2 hover:text-ink")
                }
              >
                {NAV_ICONS[item.to]}
                {item.label}
              </NavLink>
            ))}
          </nav>
          <div className="row-start-2 flex min-w-0 items-center gap-2.5 font-medium sm:col-start-2 sm:row-start-1 sm:justify-self-end xl:col-start-3">
            <ThemeToggle />
            <span title={userName} className="min-w-0 wrap-anywhere leading-tight">
              {userName}
            </span>
            <span
              aria-hidden="true"
              className="grid size-8 shrink-0 place-items-center rounded-full bg-ink text-xs text-surface"
            >
              {initials(userName)}
            </span>
            {onSignOut && (
              <Button
                variant="ghost"
                size="sm"
                className="shrink-0"
                leadingIcon={<LogOut className="size-3.5" strokeWidth={1.75} />}
                onClick={onSignOut}
              >
                Вийти
              </Button>
            )}
          </div>
        </div>
      </header>
      <main
        id="main"
        tabIndex={-1}
        className="outline-none mx-auto max-w-[1160px] px-4 py-6 sm:px-6"
      >
        <div key={pathname.split("/")[1]} className="fade-in">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
