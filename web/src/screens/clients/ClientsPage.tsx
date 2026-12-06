import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { useFeatures } from "../../auth/useFeatures";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ErrorDetail } from "../../kit/ErrorDetail";
import { Loading } from "../../kit/Loading";
import { NotFound } from "../../kit/NotFound";
import { PageHead, SearchBox } from "../../kit/PageHead";
import { Pager } from "../../kit/Pager";
import { TopBar } from "../../kit/TopBar";
import { useUrlPage, useUrlSearch } from "../../kit/lists";
import {
  CLIENT_TABS,
  CLIENTS_PER_PAGE,
  FREQUENCY_NAMES,
  ROLE_NAMES,
  inTab,
  matches,
  pageTitle,
  statusChip,
  type Client,
  type ClientReturn,
  type ClientTab,
} from "./clients";

type Out = { today: string; clients: Client[]; truncated: boolean };

function Due({ r }: { r: ClientReturn }) {
  return (
    <>
      {r.form_name} · {r.period_label}
      <span className="sub2 num">{r.due_date ? formatDate(r.due_date) : "check the portal"}</span>
    </>
  );
}

/**
 * The client view for accountants (docs/CA_WORKSPACE.md, mocks ca-workspace v1, D-134): every business the person
 * sees returns for, late ones first, with the next return due. Read only; Open goes into the business with the
 * person's own role. Shown only while the server's switch is on; the server refuses the data anyway when it is off.
 */
export function ClientsPage() {
  const features = useFeatures();
  const businesses = useMyBusinesses();
  const [params, setParams] = useSearchParams();
  const { search, setSearch, q } = useUrlSearch(params, setParams);
  const { page, setPage } = useUrlPage(params, setParams);
  const tab = (CLIENT_TABS.find((t) => t.value === params.get("show"))?.value ?? "all") as ClientTab;

  const list = useQuery<Out, ApiError>({
    queryKey: ["me", "clients"],
    queryFn: () => call(() => api.GET("/api/v1/me/clients")),
    enabled: features.client_workspace,
  });

  // The switch arrives with the business list: wait for it rather than flash "not found".
  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading query={businesses} />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page">
        <Banner tone="error">
          {errorText(businesses.error)}
          <ErrorDetail error={businesses.error} />
        </Banner>
      </main>
    );
  }
  if (!features.client_workspace) return <NotFound />;

  const setTab = (value: ClientTab) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete("page");
      if (value === "all") next.delete("show");
      else next.set("show", value);
      return next;
    });

  const all = list.data?.clients ?? [];
  const searched = all.filter((c) => matches(c, q));
  const shown = searched.filter((c) => inTab(c, tab));
  const rows = shown.slice(page * CLIENTS_PER_PAGE, (page + 1) * CLIENTS_PER_PAGE);
  const title = pageTitle((businesses.data ?? []).map((b) => b.role));

  return (
    <>
      <TopBar />
      <main className="page page-wide clients">
        <PageHead
          crumbs={[{ label: "Your businesses", to: "/businesses" }, { label: title }]}
          title={title}
          sub={list.data ? `Returns of the last four quarters; due dates from the GST calendar. Today ${formatDate(list.data.today)}.` : undefined}
        />
        {list.isPending && <Loading query={list} />}
        {list.error && (
          <Banner tone="error">
            {errorText(list.error)}
            <ErrorDetail error={list.error} />{" "}
            <Button type="button" variant="link" onClick={() => list.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {list.isSuccess && all.length === 0 && (
          <p className="empty-note">
            You don't see returns in any business yet. A business adds you from Settings &gt; Your team.{" "}
            <Link to="/businesses">Your businesses</Link>
          </p>
        )}
        {list.isSuccess && all.length > 0 && (
          <>
            {list.data.truncated && (
              <Banner>Showing the first {all.length} businesses by name. Use search in Your businesses for the rest.</Banner>
            )}
            <div className="toolbar">
              <SearchBox id="client-search" label="Search name or GSTIN" value={search} onChange={setSearch} />
              <div className="row" role="group" aria-label="Show">
                {CLIENT_TABS.map((t) => (
                  <button key={t.value} type="button" className="fchip" aria-pressed={tab === t.value} onClick={() => setTab(t.value)}>
                    {t.label} <span className="num">{searched.filter((c) => inTab(c, t.value)).length}</span>
                  </button>
                ))}
              </div>
            </div>
            <section className="panel" aria-label={title}>
              {rows.length === 0 ? (
                <p className="empty">
                  No client matches.{" "}
                  {(q || tab !== "all") && (
                    <Button
                      type="button"
                      variant="link"
                      onClick={() => {
                        setSearch("");
                        setTab("all");
                      }}
                    >
                      Clear search
                    </Button>
                  )}
                </p>
              ) : (
                <div className="tablewrap">
                  <table className="ltable products clients-table">
                    <thead>
                      <tr>
                        <th scope="col">Business</th>
                        <th scope="col">Your role</th>
                        <th scope="col">Filing</th>
                        <th scope="col">Next due</th>
                        <th scope="col" className="r">
                          Overdue
                        </th>
                        <th scope="col">Status</th>
                        <th scope="col">
                          <span className="visually-hidden">Open</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((c) => {
                        const chip = statusChip(c);
                        // Set up needed: Home, whose checklist says what is missing (a CA can't edit settings).
                        const to = c.status === "setup_needed" ? `/b/${c.business_id}/home` : `/b/${c.business_id}/filing`;
                        return (
                          <tr key={c.business_id}>
                            <td>
                              <strong className="pname">{c.display_name}</strong>
                              <span className="sub2 num">{c.gstin ?? "No GSTIN yet"}</span>
                            </td>
                            <td data-label="Your role">{ROLE_NAMES[c.role]}</td>
                            <td data-label="Filing">{c.filing_frequency ? FREQUENCY_NAMES[c.filing_frequency] : "Not set"}</td>
                            <td data-label="Next due">{c.next_due ? <Due r={c.next_due} /> : <span className="faint">—</span>}</td>
                            <td data-label="Overdue" className="r" title={c.overdue.map((o) => `${o.form_name} ${o.period_label}`).join(", ") || undefined}>
                              {c.overdue_count ? <span className="num">{c.overdue_count}</span> : <span className="faint">—</span>}
                            </td>
                            <td data-label="Status">
                              <span className={chip.tone ? `chip chip-${chip.tone}` : "chip"}>{chip.text}</span>
                            </td>
                            <td className="r">
                              <Link className="btn btn-secondary btn-sm" to={to} aria-label={`Open ${c.display_name}`}>
                                Open
                              </Link>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              {shown.length > CLIENTS_PER_PAGE && (
                <Pager page={page} size={CLIENTS_PER_PAGE} shown={rows.length} total={shown.length} noun="businesses" onPage={setPage} />
              )}
            </section>
          </>
        )}
      </main>
    </>
  );
}
