import { Link, useParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canPrepareReturns } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate, todayIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { PageHead } from "../../kit/PageHead";
import { TopBar } from "../../kit/TopBar";
import { useAnnualYears, type Year } from "./useAnnual";

const DAY = 24 * 60 * 60 * 1000;
/** Whole days from `today` to `day` (both YYYY-MM-DD); negative once the day has passed. */
export const daysUntil = (day: string, today: string) => Math.round((Date.parse(day) - Date.parse(today)) / DAY);

/** What is recorded for a year, in the seller's words. */
export function outcomeText(y: Pick<Year, "outcome" | "year_over">): { label: string; tone: string } {
  if (y.outcome?.kind === "filed") return { label: "Filed", tone: "chip-ok" };
  if (y.outcome?.kind === "not_required") return { label: "Not required", tone: "chip-ok" };
  return y.year_over ? { label: "Nothing recorded", tone: "chip-warn" } : { label: "Year not over", tone: "" };
}

/**
 * Annual return (GSTR-9), the list of financial years (#706, mocks annual-return v1, screen 1). Behind the switch
 * `filing.gstr9.enabled`: while it is off the server answers 404 and this screen is the not-found page.
 */
export function AnnualReturnsPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canPrepareReturns(business.role));
  const years = useAnnualYears(businessId, allowed);

  if (businesses.isPending || (allowed && years.isPending)) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page">
        <Banner tone="error">{errorText(businesses.error)}</Banner>
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!allowed) return <NoAccess businessId={businessId} />;
  if (years.error?.status === 404) return <NotFound />;
  const today = todayIst();
  const rows = years.data?.years ?? [];

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead
          crumbs={[{ label: "GST filing", to: `/b/${businessId}/filing` }, { label: "Annual return" }]}
          title="Annual return (GSTR-9)"
          sub="One return a year for each GSTIN. Kartaa adds up the year from the returns you filed here. You file it yourself on the GST portal."
        />
        {years.error && <Banner tone="error">{errorText(years.error)}</Banner>}
        {years.data && years.data.gstin === null ? (
          <section className="panel">
            <p className="empty">This business has no GSTIN, so it has no annual return.</p>
          </section>
        ) : (
          <section className="panel" aria-label="Financial years">
            <div className="tablewrap" tabIndex={0} role="region" aria-label="Financial years">
              <table className="rowcards ltable">
                <thead>
                  <tr>
                    <th scope="col">Financial year</th>
                    <th scope="col">Due date</th>
                    <th scope="col">Monthly returns filed in Kartaa</th>
                    <th scope="col">Annual return</th>
                    <th scope="col">
                      <span className="visually-hidden">Open</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((y) => {
                    const left = daysUntil(y.due_date, today);
                    const o = outcomeText(y);
                    return (
                      <tr key={y.fy}>
                        <th scope="row" data-label="Financial year">{y.fy}</th>
                        <td data-label="Due date">
                          <span className="num">{formatDate(y.due_date)}</span>
                          {!y.outcome && y.year_over && left >= 0 && <span className="chip chip-warn" style={{ marginLeft: 8 }}>{left === 0 ? "Due today" : `${left} day${left === 1 ? "" : "s"} left`}</span>}
                          {!y.outcome && y.year_over && left < 0 && <span className="chip chip-bad" style={{ marginLeft: 8 }}>Past due</span>}
                          <span className="sub2">Unless the government extends it</span>
                        </td>
                        <td data-label="Monthly returns filed in Kartaa">{y.returns_filed === 0 ? "None" : `${y.returns_filed} of ${y.returns_expected}${y.year_over ? "" : " so far"}`}</td>
                        <td data-label="Annual return">
                          <span className={`chip ${o.tone}`}>{o.label}</span>
                          {y.outcome?.kind === "filed" && y.outcome.filed_on && <span className="sub2">on {formatDate(y.outcome.filed_on)}</span>}
                        </td>
                        <td className="r">
                          <Link className="btn btn-secondary btn-sm" to={`/b/${businessId}/annual-returns/${y.fy}`} aria-label={`Open the annual return for ${y.fy}`}>
                            Open
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        )}
        <p className="hint">GSTR-9A (composition) and GSTR-9C are not supported. If you were under composition for part of the year you also need GSTR-9A.</p>
      </main>
    </>
  );
}
