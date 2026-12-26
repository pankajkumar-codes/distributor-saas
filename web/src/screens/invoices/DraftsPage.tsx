import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { canViewDrafts, isSupport } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate, formatDateTimeIst } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { EmptyState } from "../../kit/EmptyState";
import { InvoicingLink, InvoicingOffNotice, useInvoicingOff } from "../../kit/Invoicing";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { MembersOnly, useSupportView } from "../../kit/SupportView";
import { NotFound } from "../../kit/NotFound";
import { Pager } from "../../kit/Pager";
import { TopBar } from "../../kit/TopBar";
import { ListScroll, SortSelect, SortTh } from "../../kit/SortableTable";
import { useUrlPage, useUrlSort } from "../../kit/lists";
import { buyerOf } from "./buyer";

type Page = components["schemas"]["DraftPageOut"];
const SORTS = [
  { key: "buyer", label: "Buyer" },
  { key: "doc_date", label: "Invoice date" },
  { key: "status", label: "Status" },
  { key: "updated_at", label: "Last saved" },
  { key: "total", label: "Total" },
] as const;
const SORT_KEYS = SORTS.map((s) => s.key);

/** Invoices saved as drafts and not finalized yet, the most recently saved first unless sorted by a column, a page at a time. */
export function DraftsPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewDrafts(business));
  const [params, setParams] = useSearchParams();
  const { page, setPage, per, setPer } = useUrlPage(params, setParams);
  const sorting = useUrlSort(params, setParams, SORT_KEYS, "-updated_at");
  const { sort } = sorting;
  const list = useQuery<Page, ApiError>({
    queryKey: ["b", businessId, "drafts", "list", "page", page, per, sort],
    enabled: allowed,
    placeholderData: keepPreviousData,
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/drafts", {
          params: { path: { business_id: businessId }, query: { kind: "invoice", sort, limit: per, offset: page * per } },
        }),
      ),
  });
  const off = useInvoicingOff(allowed ? businessId : undefined);
  const support = useSupportView() !== undefined;
  if (businesses.isPending) return <main className="page" aria-busy="true"><Loading /></main>;
  if (business && isSupport(business) && !allowed) return <NoAccess businessId={businessId} />;
  if (!allowed) return <NotFound />;
  const drafts = list.data?.items ?? [];
  return (
    <>
      <TopBar title={business!.display_name} gstin={business!.gstin} />
      <main className="page page-wide list-page">
        <p className="eyebrow">Sell / Draft invoices</p>
        <div className="between">
          <h1>Draft invoices</h1>
          {!support && (
            <InvoicingLink businessId={businessId} className="btn btn-primary" to={`/b/${businessId}/invoices/new`}>
              Start a new invoice
            </InvoicingLink>
          )}
        </div>
        {off && <InvoicingOffNotice businessId={businessId} doing="finish a draft" />}
        <p className="hint">Drafts are not GST records.<MembersOnly> Open one to finish and create it.</MembersOnly></p>
        {list.error && <Banner tone="error">{errorText(list.error)}</Banner>}
        {list.isPending && <Loading query={list} />}
        {list.isSuccess && (
          <section className="panel" aria-label="Drafts">
            {drafts.length === 0 && page === 0 ? (
              <EmptyState title="No drafts" action={off || support ? undefined : { to: `/b/${businessId}/invoices/new`, label: "Start a new invoice" }}>
                An invoice you start and don't finish is kept here until you issue or delete it.
              </EmptyState>
            ) : (
              <>
                <SortSelect options={SORTS} state={sorting} />
                <ListScroll at={`${page} ${per} ${sort}`}>
                  <table className="products">
                    <thead>
                      <tr>
                        <SortTh column="buyer" state={sorting}>Buyer</SortTh>
                        <SortTh column="doc_date" state={sorting}>Invoice date</SortTh>
                        <SortTh column="status" state={sorting}>Status</SortTh>
                        <SortTh column="updated_at" state={sorting}>Last saved</SortTh>
                        <SortTh column="total" state={sorting} right>Total</SortTh>
                      </tr>
                    </thead>
                    <tbody>
                      {drafts.map((d) => (
                        <tr key={d.id}>
                          <td data-label="Buyer">
                            {/* A draft opens in its editor, which support can't use. */}
                            <MembersOnly instead={<strong>{buyerOf(d)}</strong>}>
                              <Link to={`/b/${businessId}/invoices/${d.id}`}>
                                <strong>{buyerOf(d)}</strong>
                              </Link>
                            </MembersOnly>
                          </td>
                          <td data-label="Invoice date" className="num">
                            {d.doc_date ? formatDate(d.doc_date) : <span className="hint">Day you create it</span>}
                          </td>
                          <td data-label="Status">
                            {d.ready === null ? <span className="chip">Not checked yet</span> : d.ready ? <span className="chip chip-ok">Ready to create</span> : <span className="chip chip-warn">Needs fixes</span>}
                          </td>
                          <td data-label="Last saved" className="num">
                            {formatDateTimeIst(d.updated_at)}
                          </td>
                          <td data-label="Total" className="r num">
                            {d.total ? formatRupees(d.total) : "—"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </ListScroll>
              </>
            )}
            {!(drafts.length === 0 && page === 0) && <Pager page={page} size={per} onSize={setPer} shown={drafts.length} hasMore={list.data.has_more} noun="drafts" onPage={setPage} />}
          </section>
        )}
      </main>
    </>
  );
}
