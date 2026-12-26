import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link, Navigate, NavLink, useNavigate } from "react-router-dom";

import { api, call } from "../api/client";
import { errorText, type ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { signOut } from "../auth/session";
import { Banner } from "../kit/Banner";
import { Button } from "../kit/Button";
import { KartaaMark } from "../kit/KartaaMark";
import { Loading } from "../kit/Loading";
import { NotFound } from "../kit/NotFound";

export type StaffMe = components["schemas"]["StaffMe"];
export type Area = StaffMe["areas"][number];
export type Role = StaffMe["role"];

export const ROLES: { value: Role; label: string; can: string }[] = [
  { value: "support", label: "Support", can: "Answers support requests and opens businesses that gave support access. No customer numbers or emails." },
  { value: "marketing", label: "Marketing", can: "Customer numbers and email lists. No access to any business." },
  { value: "product", label: "Product", can: "Customer numbers, and business names in the lists behind them. No emails." },
  { value: "owner", label: "Owner", can: "Everything, including adding and removing people." },
];
export const roleLabel = (role: Role) => ROLES.find((r) => r.value === role)!.label;

/** Whether a person with these areas may open a page that needs `need` (any one of them, when it is a list). */
export const opens = (areas: Area[] | undefined, need: Area | Area[]) => (Array.isArray(need) ? need : [need]).some((a) => areas?.includes(a));

const PAGES: { to: string; label: string; area: Area | Area[] }[] = [
  { to: "/requests", label: "Requests", area: "support" },
  { to: "/support", label: "Support", area: "support" },
  { to: "/metrics", label: "Metrics", area: ["numbers", "support"] }, // support sees only the Support tab
  { to: "/customers", label: "Customers", area: "numbers" },
  { to: "/people", label: "Team", area: "team" },
];

export function useStaffMe() {
  return useQuery<StaffMe, ApiError>({ queryKey: ["staff", "me"], queryFn: () => call(() => api.GET("/api/v1/staff/me")) });
}

/**
 * The frame of every internal page: it asks who is signed in, sends them to turn on two-step sign-in first, and shows the
 * page only if their role covers its area. The server checks the same on every request; this only picks what to draw.
 */
export function StaffPage({ area, children }: { area?: Area | Area[]; children: (me: StaffMe) => ReactNode }) {
  const navigate = useNavigate();
  const me = useStaffMe();
  const out = async () => {
    await signOut({ rememberPage: false });
    navigate("/signin", { replace: true });
  };
  // Back from turning two-step sign-in on, the remembered answer still says off: wait for the new one.
  const waiting = me.isPending || (me.isFetching && !me.data?.two_step_on);
  if (me.error?.status === 404) return <NotFound />;
  return (
    <>
      <header className="top staff-top">
        <Link to="/" aria-label="Home">
          <KartaaMark size={28} />
        </Link>
        <nav aria-label="Main">
          {PAGES.filter((p) => opens(me.data?.areas, p.area)).map((p) => (
            <NavLink key={p.to} to={p.to}>
              {p.label}
            </NavLink>
          ))}
        </nav>
        <span className="sp" />
        <Button type="button" variant="link" onClick={out}>
          Sign out
        </Button>
      </header>
      <main className="page" aria-busy={waiting || undefined}>
        {me.error ? (
          <Banner tone="error">
            {errorText(me.error)}{" "}
            <Button type="button" variant="link" onClick={() => me.refetch()}>
              Try again
            </Button>
          </Banner>
        ) : waiting || !me.data ? (
          <Loading query={me} />
        ) : !me.data.two_step_on ? (
          <>
            <h1>Turn on two-step sign-in first</h1>
            <p>Every account here needs it. You'll use an authenticator app on your phone, such as Google Authenticator.</p>
            <Link className="btn btn-primary" to="/account/security">
              Turn on two-step sign-in
            </Link>
          </>
        ) : area && !opens(me.data.areas, area) ? (
          <>
            <h1>Your role doesn't include this page</h1>
            <p>Ask the owner if you need it.</p>
          </>
        ) : (
          children(me.data)
        )}
      </main>
    </>
  );
}

/** "/": the first page this person's role opens. */
export function StaffHome() {
  return (
    <StaffPage>
      {(me) => {
        const first = PAGES.find((p) => opens(me.areas, p.area));
        return first ? <Navigate to={first.to} replace /> : null;
      }}
    </StaffPage>
  );
}
