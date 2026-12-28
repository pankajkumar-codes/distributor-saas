import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canUpload, canViewPurchases } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Loading } from "../../kit/Loading";
import { NoAccess } from "../../kit/NoAccess";
import { NotFound } from "../../kit/NotFound";
import { PageHead } from "../../kit/PageHead";
import { TopBar } from "../../kit/TopBar";
import { formatDate } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { KIND_NAME, NoteForm, blankNote, noteWithoutBillBody } from "./NoteForm";
import { PURPOSE_NAME, useAddNoteWithoutBill, useSupplierNotes, type Purpose } from "./usePurchases";

/**
 * Every credit and debit note your suppliers sent (#890), and a form for one whose bill isn't in Kartaa, such as
 * Amazon's fee credit notes. A note on a bill you confirmed is added from that bill's page, or here by naming its number.
 */
export function SupplierNotesPage() {
  const { businessId = "" } = useParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const notes = useSupplierNotes(businessId);
  const add = useAddNoteWithoutBill(businessId);
  const [saved, setSaved] = useState<string | null>(null);

  if (businesses.isPending) return <main className="page" aria-busy="true"><Loading /></main>;
  if (!business) return <NotFound />;
  if (!canViewPurchases(business)) return <NoAccess businessId={businessId} />;
  const list = notes.data?.notes;

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead
          crumbs={[{ label: "Sell" }, { label: "Purchase invoices", to: `/b/${businessId}/purchases` }, { label: "Supplier notes" }]}
          title="Supplier notes"
          sub="Credit and debit notes your suppliers sent. A credit note takes its tax off your GSTR-3B input tax in the month of the note, and a debit note adds to it. A note never changes your stock."
        />
        <div className="cols2">
          <section className="panel" aria-labelledby="all-notes-h">
            <div className="panel-h">
              <h2 id="all-notes-h">Notes recorded</h2>
            </div>
            {notes.isPending && <Loading query={notes} />}
            {notes.error && <Banner tone="error">{errorText(notes.error)}</Banner>}
            {list?.length === 0 && <p className="empty">No supplier notes yet.</p>}
            {!!list?.length && (
              <div className="scrollpanel" tabIndex={0} role="region" aria-label="Supplier notes">
                <table className="rowcards ltable">
                  <thead>
                    <tr>
                      <th scope="col">Note</th>
                      <th scope="col">Supplier</th>
                      <th scope="col">Against</th>
                      <th scope="col" className="r">Tax</th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.map((n) => (
                      <tr key={n.id}>
                        <td data-label="Note">
                          <span className="num">{n.note_number}</span>
                          <div className="sub2">
                            {KIND_NAME[n.kind]}, {formatDate(n.note_date)}
                          </div>
                        </td>
                        <td data-label="Supplier">
                          {n.supplier_name ?? <span className="num">{n.supplier_gstin}</span>}
                          {n.purpose && <div className="sub2">{PURPOSE_NAME[n.purpose as Purpose]}{n.reverse_charge ? ", reverse charge" : ""}</div>}
                        </td>
                        <td data-label="Against">
                          {n.review_id ? (
                            <Link className="num" to={`/b/${businessId}/purchase-invoices/${n.review_id}`}>
                              {n.doc_number}
                            </Link>
                          ) : n.doc_number ? (
                            <span className="num" title="This bill isn't in Kartaa">{n.doc_number}</span>
                          ) : (
                            <span className="sub2">No bill in Kartaa</span>
                          )}
                        </td>
                        <td data-label="Tax" className="r num" style={{ whiteSpace: "nowrap" }}>
                          {n.kind === "credit" ? "−" : "+"}
                          {formatRupees(n.tax_total)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {canUpload(business.role) && (
            <section className="panel" aria-labelledby="add-note-h">
              <div className="panel-h">
                <h2 id="add-note-h">Add a note</h2>
              </div>
              <NoteForm
                initial={blankNote()}
                pending={add.isPending}
                error={add.error}
                onSubmit={(v, reset) => {
                  setSaved(null);
                  add.mutate(noteWithoutBillBody(v), {
                    onSuccess: (n) => {
                      setSaved(`${KIND_NAME[n.kind]} ${n.note_number} added${n.review_id ? ` on bill ${n.doc_number}` : ""}.`);
                      reset();
                    },
                  });
                }}
              />
              {saved && <Banner>{saved}</Banner>}
            </section>
          )}
        </div>
      </main>
    </>
  );
}
