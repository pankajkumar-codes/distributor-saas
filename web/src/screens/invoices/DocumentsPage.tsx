import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { canCreateDocuments, canViewDocuments, isSupport } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { EmptyState } from "../../kit/EmptyState";
import { InvoicingLink, InvoicingOffNotice, useInvoicingOff } from "../../kit/Invoicing";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { Pager } from "../../kit/Pager";
import { ListScroll, SortSelect, SortTh } from "../../kit/SortableTable";
import { useUrlPage, useUrlSort } from "../../kit/lists";
import { TopBar } from "../../kit/TopBar";
import { STATUS_CHIP, usePaymentsOn } from "../payments/usePayments";

type Page = components["schemas"]["DocumentsOut"];
const SORTS = [
  { key: "number", label: "Number" },
  { key: "date", label: "Date" },
  { key: "buyer", label: "Buyer" },
  { key: "total", label: "Total" },
  { key: "payment", label: "Payment" },
] as const;
const SORT_KEYS = SORTS.map((s) => s.key);

/** The invoices issued so far, newest first unless sorted by a column, a page at a time. Practice ones say so. */
export function DocumentsPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewDocuments(business)); // documents.view: the CA reads too (#522)
  const mayCreate = Boolean(business && canCreateDocuments(business.role));
  const [params, setParams] = useSearchParams();
  const { page, setPage, per, setPer } = useUrlPage(params, setParams);
  const sorting = useUrlSort(params, setParams, SORT_KEYS);
  const { sort } = sorting;
  const paymentsOn = usePaymentsOn(businessId, allowed); // #599: the Payment column, only while payments are on
  const list = useQuery<Page, ApiError>({
    queryKey: ["b", businessId, "drafts", "documents", "page", page, per, sort],
    enabled: allowed,
    placeholderData: keepPreviousData,
    queryFn: () =>
      call(() =>
        api.GET("/api/v1/b/{business_id}/documents", { params: { path: { business_id: businessId }, query: { sort, limit: per, offset: page * per } } }),
      ),
  });
  const off = useInvoicingOff(allowed ? businessId : undefined);
  if (businesses.isPending) return <main className="page" aria-busy="true"><Loading /></main>;
  if (business && isSupport(business) && !allowed) return <NoAccess businessId={businessId} />;
  if (!allowed) return <NotFound />;
  const docs = list.data?.documents ?? [];
  return (
    <>
      <TopBar title={business!.display_name} gstin={business!.gstin} />
      <main className="page page-wide list-page">
        <p className="eyebrow">Sell / Issued invoices</p>
        <div className="between">
          <h1>Issued invoices</h1>
          {mayCreate && (
            <InvoicingLink businessId={businessId} className="btn btn-primary" to={`/b/${businessId}/invoices/new`}>
              New invoice
            </InvoicingLink>
          )}
        </div>
        {off && <InvoicingOffNotice businessId={businessId} />}
        <p className="hint">
          Issued invoices are locked.{mayCreate && !off && " To lower what a buyer owes, open the invoice and choose Adjust invoice."}
        </p>
        {list.error && <Banner tone="error">{errorText(list.error)}</Banner>}
        {list.isPending && <Loading query={list} />}
        {list.isSuccess && (
          <section className="panel" aria-label="Invoices">
            {docs.length === 0 && page === 0 ? (
              <EmptyState title="No invoices issued yet" action={mayCreate && !off ? { to: `/b/${businessId}/invoices/new`, label: "Start your first invoice" } : undefined}>
                Every invoice you issue shows here, newest first, ready to share or download as a PDF.
              </EmptyState>
            ) : (
              <>
                <SortSelect options={paymentsOn ? SORTS : SORTS.filter((s) => s.key !== "payment")} state={sorting} />
                <ListScroll at={`${page} ${per} ${sort}`}>
                  <table className="products">
                    <thead>
                      <tr>
                        <SortTh column="number" state={sorting}>Number</SortTh>
                        <SortTh column="date" state={sorting}>Date</SortTh>
                        <SortTh column="buyer" state={sorting}>Buyer</SortTh>
                        <SortTh column="total" state={sorting} right>Total</SortTh>
                        {paymentsOn && <SortTh column="payment" state={sorting}>Payment</SortTh>}
                      </tr>
                    </thead>
                    <tbody>
                      {docs.map((d) => (
                        <tr key={d.id}>
                          <td data-label="Number" className="num">
                            <Link to={`/b/${businessId}/documents/${d.id}`}>
                              <strong>{d.doc_number}</strong>
                            </Link>
                            {d.kind === "credit_note" && <span className="chip"> Credit note</span>}
                            {d.kind === "debit_note" && <span className="chip"> Debit note</span>}
                            {d.cancel_reason && <span className="chip chip-bad"> Cancelled</span>}
                            {d.is_practice && <span className="chip chip-warn"> Practice</span>}
                          </td>
                          <td data-label="Date" className="num">
                            {formatDate(d.doc_date)}
                          </td>
                          <td data-label="Buyer">{d.counterparty_name ?? "—"}</td>
                          <td data-label="Total" className="r num">
                            {d.kind === "credit_note" ? `−${formatRupees(d.doc_total)}` : formatRupees(d.doc_total)}
                          </td>
                          {paymentsOn && (
                            <td data-label="Payment">
                              {d.payment_status && d.payment_status !== "cancelled" ? (
                                <span className={`chip ${STATUS_CHIP[d.payment_status]?.tone ?? ""}`}>{STATUS_CHIP[d.payment_status]?.label ?? d.payment_status}</span>
                              ) : (
                                "—"
                              )}
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </ListScroll>
              </>
            )}
            {!(docs.length === 0 && page === 0) && <Pager page={page} size={per} onSize={setPer} shown={docs.length} hasMore={list.data.has_more} noun="invoices" onPage={setPage} />}
          </section>
        )}
      </main>
    </>
  );
}
