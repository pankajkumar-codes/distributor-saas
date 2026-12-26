import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canMarkPaid, canViewDocuments, isSupport } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { Pager } from "../../kit/Pager";
import { ListScroll, SortSelect, SortTh } from "../../kit/SortableTable";
import { useUrlPage, useUrlSort } from "../../kit/lists";
import { TopBar } from "../../kit/TopBar";
import { ReminderDialog } from "./ReminderDialog";
import { useOpenInvoices, usePaymentSettings, useReceivables, type Receivables } from "./usePayments";

const AGES: { key: keyof Receivables["buckets"]; label: string }[] = [
  { key: "not_due", label: "Not yet due" },
  { key: "d1_30", label: "1-30 days late" },
  { key: "d31_60", label: "31-60" },
  { key: "d61_90", label: "61-90" },
  { key: "d90_plus", label: "Over 90" },
];
const days = (n: number) => `${n} day${n === 1 ? "" : "s"}`;
const SORTS = [
  { key: "customer", label: "Customer" },
  { key: "open_invoices", label: "Open invoices" },
  { key: "overdue", label: "Overdue" },
  { key: "owed", label: "Owed" },
] as const;
const SORT_KEYS = SORTS.map((s) => s.key);
type Customer = Receivables["customers"][number];
const slug = (c: { customer_id: string | null }) => c.customer_id ?? "cash";

/** Sell / Money owed (mocks v1 C, #599 O-2): what customers still owe, most overdue first unless sorted. The figures on top cover every customer, whatever the page. Only while payments are on. */
export function ReceivablesPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewDocuments(business));
  const settings = usePaymentSettings(businessId, allowed);
  const on = settings.data?.enabled === true;
  const [params, setParams] = useSearchParams();
  const { page, setPage, per, setPer } = useUrlPage(params, setParams);
  const sorting = useUrlSort(params, setParams, SORT_KEYS, "-overdue");
  const { sort } = sorting;
  const list = useReceivables(businessId, { page, per, sort }, allowed && on);
  const [remind, setRemind] = useState<Customer | null>(null);
  if (businesses.isPending || (allowed && settings.isPending)) return <main className="page" aria-busy="true"><Loading /></main>;
  if (business && isSupport(business) && !allowed) return <NoAccess businessId={businessId} />;
  if (!allowed || !on) return <NotFound />;
  const r = list.data;
  return (
    <>
      <TopBar title={business!.display_name} gstin={business!.gstin} />
      <main className="page page-wide list-page">
        <p className="eyebrow">Sell</p>
        <h1>Money owed</h1>
        <p className="hint">
          What your customers still owe on issued invoices, after credit notes, debit notes and the payments you recorded.{r && ` Today ${formatDate(r.today)}.`}
        </p>
        {list.error && <Banner tone="error">{errorText(list.error)}</Banner>}
        {list.isPending && <Loading query={list} />}
        {r && (
          <>
            <div className="stats3">
              <div className="stat">
                <div className="sub2">Total owed</div>
                <div className="big num">{formatRupees(r.total)}</div>
                <div className="sub2">
                  {r.open_invoices} invoice{r.open_invoices === 1 ? "" : "s"}, {r.customer_count} customer{r.customer_count === 1 ? "" : "s"}
                </div>
              </div>
              <div className="stat">
                <div className="sub2">Overdue</div>
                <div className={r.overdue_invoices ? "big num bad" : "big num"}>{formatRupees(r.overdue)}</div>
                <div className="sub2">
                  {r.overdue_invoices} invoice{r.overdue_invoices === 1 ? "" : "s"}
                </div>
              </div>
              <div className="stat">
                <div className="sub2">Not yet due</div>
                <div className="big num">{formatRupees(r.buckets.not_due)}</div>
              </div>
            </div>
            <dl className="ages" aria-label="By days past the due date">
              {AGES.map((a) => (
                <div key={a.key}>
                  <dt className="sub2">{a.label}</dt>
                  <dd className="num">{formatRupees(r.buckets[a.key])}</dd>
                </div>
              ))}
            </dl>
            <section className="panel" aria-label="Customers who owe you">
              {r.customer_count === 0 ? (
                <p className="pad">Nobody owes you money right now. Invoices you issue show here until they are paid.</p>
              ) : (
                <>
                  <SortSelect options={SORTS} state={sorting} />
                  <ListScroll at={`${page} ${per} ${sort}`}>
                    <table className="products">
                      <thead>
                        <tr>
                          <SortTh column="customer" state={sorting}>Customer</SortTh>
                          <SortTh column="open_invoices" state={sorting} right>Open invoices</SortTh>
                          <SortTh column="overdue" state={sorting} right>Overdue</SortTh>
                          <SortTh column="owed" state={sorting} right>Owed</SortTh>
                          <th scope="col"><span className="visually-hidden">Actions</span></th>
                        </tr>
                      </thead>
                      <tbody>
                        {r.customers.map((c) => (
                          <tr key={slug(c)}>
                            <td data-label="Customer">
                              <Link to={`/b/${businessId}/receivables/${slug(c)}`}>
                                <strong>{c.name ?? "Cash sales"}</strong>
                              </Link>
                              {c.practice && <span className="chip chip-warn"> Practice</span>}
                              <div className="sub2 num">{c.customer_id ? (c.gstin ?? "") : "no customer chosen"}</div>
                            </td>
                            <td data-label="Open invoices" className="r num">{c.open_invoices}</td>
                            <td data-label="Overdue" className="r">
                              {c.oldest_overdue_days > 0 ? (
                                <>
                                  <span className="chip chip-bad">{days(c.oldest_overdue_days)}</span>
                                  <div className="sub2 num">{formatRupees(c.overdue)}</div>
                                </>
                              ) : (
                                <span className="chip">not due</span>
                              )}
                            </td>
                            <td data-label="Owed" className="r num">
                              <strong>{formatRupees(c.owed)}</strong>
                            </td>
                            <td className="r">
                              {canMarkPaid(business!.role) && c.customer_id && (
                                <Button type="button" variant="secondary" className="btn-sm" onClick={() => setRemind(c)}>
                                  Send reminder
                                </Button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </ListScroll>
                  <Pager page={page} size={per} onSize={setPer} shown={r.customers.length} total={r.customer_count} noun="customers" onPage={setPage} />
                </>
              )}
            </section>
          </>
        )}
        {remind && (
          <CustomerReminder
            businessId={businessId}
            customer={remind}
            business={business!.display_name}
            upiId={settings.data?.upi_id}
            onClose={() => setRemind(null)}
          />
        )}
      </main>
    </>
  );
}

/** Loads the customer's open invoices, then opens the reminder with them listed. */
function CustomerReminder({ businessId, customer, business, upiId, onClose }: { businessId: string; customer: Customer; business: string; upiId?: string | null; onClose: () => void }) {
  const open = useOpenInvoices(businessId, slug(customer), true);
  if (open.error) return <Banner tone="error">{errorText(open.error)}</Banner>;
  if (!open.data) return null;
  return <ReminderDialog customer={open.data.name} business={business} invoices={open.data.invoices} owed={open.data.owed} upiId={upiId} onClose={onClose} />;
}
