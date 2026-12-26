import { useState } from "react";
import { Link, useParams } from "react-router-dom";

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
import { TopBar } from "../../kit/TopBar";
import { RecordPaymentDialog } from "./RecordPaymentDialog";
import { ReminderDialog } from "./ReminderDialog";
import { useOpenInvoices, usePaymentSettings, type OpenInvoices } from "./usePayments";

type Invoice = OpenInvoices["invoices"][number];

/** A customer's open invoices (mocks v1 D, #599 O-3), with Record payment on each and one Send reminder for all. */
export function CustomerOwedPage() {
  const { businessId = "", customerId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewDocuments(business));
  const settings = usePaymentSettings(businessId, allowed);
  const on = settings.data?.enabled === true;
  const open = useOpenInvoices(businessId, customerId, allowed && on);
  const [paying, setPaying] = useState<Invoice | null>(null);
  const [remind, setRemind] = useState(false);
  if (businesses.isPending || (allowed && settings.isPending)) return <main className="page" aria-busy="true"><Loading /></main>;
  if (business && isSupport(business) && !allowed) return <NoAccess businessId={businessId} />;
  if (!allowed || !on || open.error?.status === 404) return <NotFound />;
  const mayRecord = canMarkPaid(business!.role);
  const d = open.data;
  const name = d ? (d.name ?? "Cash sales") : "";
  return (
    <>
      <TopBar title={business!.display_name} gstin={business!.gstin} />
      <main className="page page-wide">
        <p className="eyebrow">
          <Link to={`/b/${businessId}/receivables`}>Sell / Money owed</Link>
        </p>
        {open.error && <Banner tone="error">{errorText(open.error)}</Banner>}
        {open.isPending && <Loading query={open} />}
        {d && (
          <>
            <div className="between">
              <h1>
                {name} <span className="muted">owes {formatRupees(d.owed)}</span>
              </h1>
              {mayRecord && d.customer_id && d.invoices.length > 0 && (
                <Button type="button" variant="secondary" onClick={() => setRemind(true)}>
                  Send reminder
                </Button>
              )}
            </div>
            {d.gstin && <p className="hint num">GSTIN {d.gstin}</p>}
            <section className="panel" aria-label="Open invoices">
              {d.invoices.length === 0 ? (
                <p className="pad">Nothing is owed on any invoice.</p>
              ) : (
                <table className="products">
                  <thead>
                    <tr>
                      <th scope="col">Invoice</th>
                      <th scope="col">Due</th>
                      <th scope="col" className="r">Total</th>
                      <th scope="col" className="r">Received</th>
                      <th scope="col" className="r">Balance</th>
                      <th scope="col"><span className="visually-hidden">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.invoices.map((i) => (
                      <tr key={i.document_id}>
                        <td data-label="Invoice">
                          <Link className="num" to={`/b/${businessId}/documents/${i.document_id}`}>
                            {i.doc_number}
                          </Link>
                          {i.is_practice && <span className="chip chip-warn"> Practice</span>}
                          <div className="sub2 num">dated {formatDate(i.doc_date)}</div>
                        </td>
                        <td data-label="Due">
                          <span className="num">{formatDate(i.due_on)}</span>
                          <div>{i.overdue_days > 0 ? <span className="chip chip-bad">{i.overdue_days} day{i.overdue_days === 1 ? "" : "s"} late</span> : <span className="chip">not due</span>}</div>
                        </td>
                        <td data-label="Total" className="r num">{formatRupees(i.total)}</td>
                        <td data-label="Received" className="r num">{formatRupees(i.received)}</td>
                        <td data-label="Balance" className="r num">
                          <strong>{formatRupees(i.balance)}</strong>
                        </td>
                        <td className="r">
                          {mayRecord && (
                            <Button type="button" variant="secondary" className="btn-sm" onClick={() => setPaying(i)}>
                              Record payment
                            </Button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
          </>
        )}
        {paying && (
          <RecordPaymentDialog
            businessId={businessId}
            documentId={paying.document_id}
            number={paying.doc_number}
            balance={paying.balance}
            invoiceDate={paying.doc_date}
            onClose={() => setPaying(null)}
          />
        )}
        {remind && d && (
          <ReminderDialog customer={d.name} business={business!.display_name} invoices={d.invoices} owed={d.owed} upiId={settings.data?.upi_id} onClose={() => setRemind(false)} />
        )}
      </main>
    </>
  );
}
