import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { api, call } from "../api/client";
import { errorText, type ApiError } from "../api/errors";
import type { components } from "../api/schema";
import { sectionNames } from "../auth/supportSections";
import { formatDateTimeIst } from "../format/dates";
import { Banner } from "../kit/Banner";
import { Button } from "../kit/Button";
import { msUntilFirst } from "../screens/settings/SupportPage";
import { Loading } from "../kit/Loading";
import { StaffPage } from "./staff";

type Grants = components["schemas"]["SupportGrants"];

/**
 * Support's page (LLD-2 §6.2): the businesses whose owner has given support access now, soonest to end first, with who
 * gave it and why. The list is the whole support team's, by design.
 */
export function SupportBusinessesPage() {
  return <StaffPage area="support">{() => <Businesses />}</StaffPage>;
}

function Businesses() {
  const grants = useQuery<Grants, ApiError>({
    queryKey: ["support", "grants"],
    queryFn: () => call(() => api.GET("/api/v1/support/grants")),
    // Drop a business from the list when its access ends, without a reload.
    refetchInterval: (q) => msUntilFirst(q.state.data?.grants.map((g) => g.expires_at) ?? []),
  });
  const list = grants.data?.grants ?? [];

  return (
    <>
        <h1>Businesses you can view</h1>
        <p className="hint">
          Owners give support read-only access for a limited time and choose what you can see. Every page you open goes into that business's audit log.
        </p>
        {grants.isPending && <Loading query={grants} />}
        {grants.error && (
          <Banner tone="error">
            {errorText(grants.error)}{" "}
            <Button type="button" variant="link" onClick={() => grants.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {grants.data && list.length === 0 && <p>No business has given support access right now.</p>}
        {list.length > 0 && (
          <ul className="list">
            {list.map((g) => (
              <li key={g.grant_id}>
                <Link to={`/b/${g.business_id}/home`}>{g.business_name}</Link>
                <span className="hint"> · access ends {formatDateTimeIst(g.expires_at)}</span>
                <p>{g.sections.length ? `Shared with you: ${sectionNames(g.sections)}` : "Nothing shared yet. Ask them to choose in Settings, Support access."}</p>
                <p className="hint">
                  Given {formatDateTimeIst(g.given_at)}
                  {g.given_by ? ` by ${g.given_by}` : ""}
                  {g.reason ? `. Reason: ${g.reason}` : ""}
                </p>
              </li>
            ))}
          </ul>
        )}
        {grants.data && (
          <nav className="card" aria-labelledby="tools">
            <h2 id="tools">Support tools</h2>
            <ul className="list">
              <li>
                <Link to="/support/totp-recovery">Remove someone's two-step sign-in</Link>
              </li>
              <li>
                <Link to="/account/security">Your two-step sign-in</Link>
              </li>
            </ul>
          </nav>
        )}
    </>
  );
}
