import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useLocation, useParams, useSearchParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { useStateCodes } from "../../api/useStateCodes";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { canEditCatalog, canViewCustomers } from "../../auth/roles";
import { Banner } from "../../kit/Banner";
import { EmptyState } from "../../kit/EmptyState";
import { ErrorDetail } from "../../kit/ErrorDetail";
import { Button } from "../../kit/Button";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { PageHead, SearchBox } from "../../kit/PageHead";
import { Pager } from "../../kit/Pager";
import { TopBar } from "../../kit/TopBar";
import { ListScroll, SortSelect, SortTh } from "../../kit/SortableTable";
import { useUrlPage, useUrlSearch, useUrlSort } from "../../kit/lists";
import { Loading } from "../../kit/Loading";

type Page = components["schemas"]["CustomerPageOut"];
type Status = "active" | "archived" | "all";

const SORTS = [
  { key: "name", label: "Customer" },
  { key: "gstin", label: "GSTIN" },
  { key: "state", label: "Billing state" },
  { key: "credit_days", label: "Credit days" },
] as const;
const SORT_KEYS = SORTS.map((s) => s.key);
const STATUSES: { value: Status; label: string }[] = [
  { value: "active", label: "Active" },
  { value: "archived", label: "Archived" },
  { value: "all", label: "All" },
];

/**
 * M9 list (LLD-3 §6.2) in the v16 Ledger look: search, status chips and sortable pages, so the
 * screen never scrolls. Status, search and page live in the URL. GSTINs and warnings are shown
 * as the server sends them: the web applies no GST rule here.
 */
export function CustomersPage() {
  const { businessId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewCustomers(business));
  const states = useStateCodes();
  const added = (useLocation().state as { added?: string } | null)?.added;
  const status = (STATUSES.find((s) => s.value === params.get("status"))?.value ?? "active") as Status;
  const { search, setSearch, q } = useUrlSearch(params, setParams);
  const { page, setPage, per, setPer } = useUrlPage(params, setParams);
  const sorting = useUrlSort(params, setParams, SORT_KEYS, "name");
  const { sort } = sorting;

  const setStatus = (value: Status) =>
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete("page");
      if (value === "active") next.delete("status");
      else next.set("status", value);
      return next;
    });

  const list = useQuery<Page, ApiError>({
    queryKey: ["b", businessId, "customers", { status, q, page, per, sort }],
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/customers", {
          params: {
            path: { business_id: businessId },
            query: { status, q: q || undefined, sort, limit: per, offset: page * per },
          },
        }),
      ),
    placeholderData: keepPreviousData,
    enabled: allowed,
  });

  if (businesses.isPending) {
    return (
      <main className="page" aria-busy="true">
        <Loading />
      </main>
    );
  }
  if (businesses.error) {
    return (
      <main className="page">
        <Banner tone="error">{errorText(businesses.error)}<ErrorDetail error={businesses.error} /></Banner>
      </main>
    );
  }
  if (business && !allowed) return <NoAccess businessId={businessId} />;
  if (!business) return <NotFound />;

  const items = list.data?.items ?? [];
  const stateName = (code: string | null) => (code ? states.data?.find((s) => s.code === code)?.name ?? code : "—");
  const canEdit = canEditCatalog(business.role);
  // The line under each name (mocks R.customers, #737): business or consumer and same or other state as this business,
  // or where it bills and ships when those differ. It only describes the record; the invoice decides the tax.
  const homeState = business.gstin?.slice(0, 2) ?? null;
  const kindLine = (c: (typeof items)[number]) => {
    const bill = c.billing.state_code;
    const ship = c.delivery_same_as_billing ? bill : (c.delivery?.state_code ?? bill);
    if (bill && ship && ship !== bill) return `Bills to ${stateName(bill)}, ships to ${stateName(ship)}`;
    const who = c.gstin ? "Business" : "Consumer";
    if (!bill || !homeState) return who;
    return `${who}, ${bill === homeState ? "same state" : "other state"}`;
  };

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide list-page">
        <PageHead crumbs={[{ label: "Sell" }, { label: "Customers" }]} title="Customers" count={status === "active" && !q ? list.data?.rows : undefined}>
          {canEdit && (
            <Link className="btn btn-primary" to={`/b/${businessId}/customers/new`}>
              New customer
            </Link>
          )}
        </PageHead>
        <div className="toolbar">
          <SearchBox id="customer-search" label="Search by name or GSTIN" value={search} onChange={setSearch} />
          <div className="row" role="group" aria-label="Show">
            {STATUSES.map((s) => (
              <button key={s.value} type="button" className="fchip" aria-pressed={status === s.value} onClick={() => setStatus(s.value)}>
                {s.label}
              </button>
            ))}
          </div>
        </div>

        {added && <Banner>Added {added}.</Banner>}
        {list.error && (
          <Banner tone="error">
            {errorText(list.error)}<ErrorDetail error={list.error} />{" "}
            <Button type="button" variant="link" onClick={() => list.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {list.isPending && <Loading query={list} />}

        {list.isSuccess && (
          <section className="panel" aria-labelledby="customers-h">
            <div className="panel-h">
              <h2 id="customers-h">{status === "active" ? "All customers" : status === "archived" ? "Archived customers" : "Active and archived"}</h2>
              {items.length > 0 && <SortSelect options={SORTS} state={sorting} />}
            </div>
            {items.length === 0 && page === 0 && !q && status === "active" ? (
              <EmptyState title="No customers yet" action={canEdit ? { to: `/b/${businessId}/customers/new`, label: "Add your first customer" } : undefined}>
                Save a buyer once, with their GSTIN and address, and pick them on every invoice.
              </EmptyState>
            ) : items.length === 0 ? (
              <p className="empty">{page > 0 ? "No more customers." : "No customers match."}</p>
            ) : (
              <ListScroll at={`${status} ${q} ${page} ${per} ${sort}`}>
                <table className="rowcards ltable">
                  <thead>
                    <tr>
                      <SortTh column="name" state={sorting}>Customer</SortTh>
                      <SortTh column="gstin" state={sorting}>GSTIN</SortTh>
                      <SortTh column="state" state={sorting}>Billing state</SortTh>
                      <SortTh column="credit_days" state={sorting} right>Credit days</SortTh>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((c) => (
                      <tr key={c.id}>
                        <td data-label="Customer">
                          <Link className="pname" to={`/b/${businessId}/customers/${c.id}`}>
                            {c.name}
                          </Link>{" "}
                          {c.status === "archived" && <span className="chip">Archived</span>}
                          <span className="sub2 kind-line">{kindLine(c)}</span>
                          {c.warnings.map((w) => (
                            <span key={w.code} className="sub2">
                              {w.message}
                            </span>
                          ))}
                        </td>
                        <td data-label="GSTIN" className={c.gstin ? "num" : "sub2"}>{c.gstin ?? "None"}</td>
                        <td data-label="Billing state">
                          {stateName(c.billing.state_code)} {c.billing.state_code && <span className="faint">({c.billing.state_code})</span>}
                        </td>
                        <td data-label="Credit days" className="r num">{c.credit_days}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ListScroll>
            )}
            {(page > 0 || items.length > 0) && (
              <Pager page={page} size={per} onSize={setPer} shown={items.length} total={list.data.rows} hasMore={list.data.has_more} noun="customers" onPage={setPage} />
            )}
          </section>
        )}
      </main>
    </>
  );
}
