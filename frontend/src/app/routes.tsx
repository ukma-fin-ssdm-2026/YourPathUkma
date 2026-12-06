// Використання ШІ: Codex відкрив перегляд власних планів до завершення онбордингу (#293). Перевірка — Vitest і TypeScript.
// Використання ШІ: файл створено за допомогою Claude (Anthropic). Перевірка: npm run typecheck, auth-ui.test.tsx.
import { Navigate, useLocation, type RouteObject } from "react-router";
import { CallbackPage } from "../auth/CallbackPage";
import { LoginPage } from "../auth/LoginPage";
import { RequireAdmin, RequireAuth } from "../auth/RequireAuth";
import { PreferencesPage } from "../features/preferences/PreferencesPage";
import { CatalogPage } from "../features/catalog/CatalogPage";
import { CertificateDetailPage } from "../features/certificates/CertificateDetailPage";
import { CertificatesPage } from "../features/certificates/CertificatesPage";
import { BuilderPage } from "../features/builder/BuilderPage";
import { DeaneryPage } from "../features/deanery/DeaneryPage";
import { PlanViewPage } from "../features/plan-view/PlanViewPage";
import { PathLayout } from "../features/plans/PathLayout";
import { PlansPage } from "../features/plans/PlansPage";
import { OnboardingPage } from "../features/profile/OnboardingPage";
import { ProfilePage } from "../features/profile/ProfilePage";
import { RequireOnboarded } from "../features/profile/RequireOnboarded";
import { AdminLayout } from "../features/admin/AdminLayout";
import { OverviewPage } from "../features/admin/OverviewPage";
import { CertificatesAdminPage } from "../features/admin/certificates/CertificatesAdminPage";
import { AuditPage } from "../features/admin/audit/AuditPage";
import { DirectionsPage } from "../features/admin/directions/DirectionsPage";
import { ModerationPage } from "../features/admin/moderation/ModerationPage";
import { SyncPage } from "../features/admin/sync/SyncPage";
import { UsersPage } from "../features/admin/users/UsersPage";
import { ConnectedLayout } from "./ConnectedLayout";
import { NotFoundPage, RouteErrorPage } from "./ErrorPages";

export function PlaceholderPage({ title }: { title: string }) {
  return (
    <div>
      <h1 className="font-display text-[22px]">{title}</h1>
      <p className="mt-2 text-ink-2">Екран у розробці.</p>
    </div>
  );
}

export const appRoutes: RouteObject[] = [
  {
    errorElement: <RouteErrorPage />,
    children: [
      { path: "/login", element: <LoginPage /> },
      { path: "/auth/callback", element: <CallbackPage /> },
      {
        element: <RequireAuth />,
        children: [
          { path: "/onboarding", element: <OnboardingPage /> },
          {
            element: <ConnectedLayout />,
            children: [
              {
                path: "/path",
                element: <PathLayout />,
                children: [
                  { path: "plan", element: <PlansPage mode="all" /> },
                  { path: "saved", element: <PlansPage mode="saved" /> },
                  { path: "plan/:id", element: <PlanViewPage /> },
                  {
                    element: <RequireOnboarded />,
                    children: [
                      { path: "create", element: <BuilderPage /> },
                      { path: "documents", element: <DeaneryPage archive /> },
                      { path: "create/document", element: <LegacyDeaneryRoute /> },
                      { path: "create/preferences", element: <PreferencesPage /> },
                    ],
                  },
                ],
              },
              {
                element: <RequireOnboarded />,
                children: [
                  { path: "/", element: <ProfilePage /> },
                  { path: "/catalog", element: <CatalogPage /> },
                  { path: "/certificates", element: <CertificatesPage /> },
                  { path: "/certificates/:id", element: <CertificateDetailPage /> },
                  {
                    element: <RequireAdmin />,
                    children: [
                      {
                        path: "/admin",
                        element: <AdminLayout />,
                        children: [
                          { index: true, element: <OverviewPage /> },
                          { path: "moderation", element: <ModerationPage /> },
                          { path: "sync", element: <SyncPage /> },
                          { path: "certificates", element: <CertificatesAdminPage /> },
                          { path: "users", element: <UsersPage /> },
                          { path: "directions", element: <DirectionsPage /> },
                          { path: "audit", element: <AuditPage /> },
                        ],
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];

function LegacyDeaneryRoute() {
  return <Navigate replace to={{ pathname: "/path/documents", search: useLocation().search }} />;
}
