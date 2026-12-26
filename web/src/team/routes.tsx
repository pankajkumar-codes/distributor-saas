import type { ReactNode } from "react";
import type { RouteObject } from "react-router-dom";

import { RequireAuth } from "../auth/AuthProvider";
import { PageTitle } from "../kit/PageTitle";
import { routes } from "../routes";
import { SecurityPage } from "../screens/settings/SecurityPage";
import { CustomersPage } from "./CustomersPage";
import { MetricsPage } from "./MetricsPage";
import { PeoplePage } from "./PeoplePage";
import { RequestPage, RequestsPage } from "./RequestsPage";
import { SetupPage } from "./SetupPage";
import { StaffHome } from "./staff";
import { SupportBusinessesPage } from "./SupportBusinessesPage";
import { TotpRecoveryPage } from "./TotpRecoveryPage";

// Pages of the site that a company account has no use for: it never owns or joins a business.
const NOT_HERE = new Set(["/", "/signup", "/onboarding/business", "/businesses", "/clients", "/invite/:token", "/account/security"]);

const page = (path: string, title: string, element: ReactNode): RouteObject => ({
  path,
  element: (
    <PageTitle title={title}>
      <RequireAuth>{element}</RequireAuth>
    </PageTitle>
  ),
});

/** The internal area (D-187): its own pages, and a business's own pages, which support opens read-only under a grant. */
export const teamRoutes: RouteObject[] = [
  page("/", "Home", <StaffHome />),
  { path: "/setup", element: <PageTitle title="Set up your account"><SetupPage /></PageTitle> },
  page("/requests", "Support requests", <RequestsPage />),
  page("/requests/:requestId", "Support request", <RequestPage />),
  page("/support", "Support", <SupportBusinessesPage />),
  page("/support/totp-recovery", "Remove two-step sign-in", <TotpRecoveryPage />),
  page("/metrics", "Metrics", <MetricsPage />),
  page("/customers", "Customers", <CustomersPage />),
  page("/people", "Team", <PeoplePage />),
  page("/account/security", "Two-step sign-in", <SecurityPage />),
  ...routes.filter((r) => !NOT_HERE.has(r.path ?? "") && r.path !== "*"),
  ...routes.filter((r) => r.path === "*"),
];
