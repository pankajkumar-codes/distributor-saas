import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canPrepareReturns, canUpload, canViewUploads } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { EmptyState } from "../../kit/EmptyState";
import { FILE_MAX, fileProblem } from "../../kit/limits";
import { NotFound } from "../../kit/NotFound";
import { TopBar } from "../../kit/TopBar";
import { PageHead } from "../../kit/PageHead";
import { Tabs } from "../../kit/Tabs";
import { formatDate, formatDateTimeIst } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { PURPOSE_NAME, readByAi, useConfirmedPurchases, useOpenDrafts, usePurchaseFiles, useSendPurchaseFile, type Purpose } from "./usePurchases";
import { NoAccess } from "../../kit/NoAccess";
import { shrinkPhoto } from "./shrinkPhoto";
import { Loading } from "../../kit/Loading";
import { useGstr2bAvailable } from "../gstr2b/useGstr2b";
import { FilePicker } from "../../kit/FilePicker";

const PURPOSES: Purpose[] = ["resale", "business_use"];
const UPLOAD_TEXT: Record<Purpose, { label: string; hint: string }> = {
  resale: {
    label: "Choose a bill for goods you'll sell (PDF, JPG, PNG or HEIC)",
    hint: "Confirming adds the products and their stock. A product you already have just gets the new quantity.",
  },
  business_use: {
    label: "Choose a bill for your business's own use (PDF, JPG, PNG or HEIC)",
    hint: "Laptops, furniture, rent, your CA's fees. Nothing is added to your products or stock. The tax shows on your GSTR-3B worksheet.",
  },
};

/**
 * Purchase invoices (R2-M2, #546 D-129): two sections. "Goods I'll sell": upload a supplier's bill, check what we read, and
 * confirming adds the products and their stock. "Setup and business use": the same, but nothing reaches products or stock;
 * the bill counts for the purchase register and the GSTR-3B worksheet. The open section lives in the URL (`?section=`).
 */
export function PurchasesPage() {
  const { businessId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const businesses = useMyBusinesses();
  const business = businesses.data?.find((b) => b.business_id === businessId);
  const allowed = Boolean(business && canViewUploads(business.role));
  const at = params.get("section") === "business_use" ? 1 : 0;
  const goodsOpen = useOpenDrafts(businessId, "resale", allowed);
  const useOpen = useOpenDrafts(businessId, "business_use", allowed);
  const gstr2b = useGstr2bAvailable(businessId, allowed); // #597: only while the switch is on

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
        <Banner tone="error">{errorText(businesses.error)}</Banner>
      </main>
    );
  }
  if (!business) return <NotFound />;
  if (!allowed) return <NoAccess businessId={businessId} />;
  const mayUpload = canUpload(business.role);
  const waiting = [goodsOpen.data?.length ?? 0, useOpen.data?.length ?? 0];
  const open = (i: number) =>
    setParams((prev) => {
      const out = new URLSearchParams(prev);
      if (i === 1) out.set("section", "business_use");
      else out.delete("section");
      return out;
    }, { replace: true });

  return (
    <>
      <TopBar title={business.display_name} gstin={business.gstin} />
      <main className="page page-wide">
        <PageHead crumbs={[{ label: "Sell" }, { label: "Purchase invoices" }]} title="Purchase invoices" sub="Upload a supplier invoice. We read it; you check it before it counts.">
          {gstr2b && (
            <Link className="btn btn-primary" to={`/b/${businessId}/gstr2b`}>
              Match with GSTR-2B
            </Link>
          )}
          {canPrepareReturns(business.role) && (
            <Link className="btn btn-secondary" to={`/b/${businessId}/period-files`}>
              Monthly and quarterly files
            </Link>
          )}
        </PageHead>
        <Tabs
          label="Purchase invoice sections"
          current={at}
          onChange={open}
          tabs={PURPOSES.map((p, i) => ({
            key: p,
            label: (
              <>
                {PURPOSE_NAME[p]} {waiting[i] > 0 && <span className="chip chip-warn">{waiting[i]}</span>}
              </>
            ),
            panel: <Section businessId={businessId} purpose={p} mayUpload={mayUpload} />,
          }))}
        />
      </main>
    </>
  );
}

function Section({ businessId, purpose, mayUpload }: { businessId: string; purpose: Purpose; mayUpload: boolean }) {
  const files = usePurchaseFiles(businessId, purpose);
  const drafts = useOpenDrafts(businessId, purpose);
  const confirmed = useConfirmedPurchases(businessId, purpose);
  const send = useSendPurchaseFile(businessId, purpose);
  const [pickProblem, setPickProblem] = useState<string>();
  // #738: an empty or too-big file is refused here, before anything is sent; the server checks again.
  const sendChecked = (file: File) => {
    const wrong = fileProblem(file, { maxBytes: FILE_MAX.file });
    setPickProblem(wrong);
    if (!wrong) send.mutate(file);
  };
  const notRead = files.data?.filter((f) => f.status === "rejected" || f.status === "pending" || f.status === "received") ?? [];
  const inputId = `purchase-file-${purpose}`;
  return (
    <>
      {mayUpload && (
        <section className="panel pad" aria-label="Upload">
          <div className="field upload-box">
            <label htmlFor={inputId}>{UPLOAD_TEXT[purpose].label}</label>
            <FilePicker
              id={inputId}
              accept=".pdf,.jpg,.jpeg,.png,.heic,application/pdf,image/*"
              disabled={send.isPending}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) sendChecked(file);
              }}
            />
            {/* #595: opens the camera on a phone and in the Android app; on a computer it picks a picture. */}
            <label className="btn btn-secondary" htmlFor={`${inputId}-camera`}>
              Take a photo of the bill
            </label>
            <input
              id={`${inputId}-camera`}
              className="visually-hidden"
              type="file"
              accept="image/*"
              capture="environment"
              disabled={send.isPending}
              onChange={async (e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) sendChecked(await shrinkPhoto(file));
              }}
            />
            <p className="hint">{UPLOAD_TEXT[purpose].hint}</p>
            {send.isPending && <p aria-busy="true">Sending…</p>}
            {pickProblem && <Banner tone="error">{pickProblem}</Banner>}
            {send.error && <Banner tone="error">{errorText(send.error)}</Banner>}
          </div>
        </section>
      )}

      <div className="cols2">
        <section className="panel" aria-labelledby={`to-check-${purpose}`}>
          <div className="panel-h">
            <h2 id={`to-check-${purpose}`}>To check</h2>
            {!!drafts.data?.length && <span className="chip chip-warn">{drafts.data.length}</span>}
          </div>
          {drafts.isPending && <Loading query={drafts} />}
          {drafts.error && <Banner tone="error">{errorText(drafts.error)}</Banner>}
          {files.error && <Banner tone="error">{errorText(files.error)}</Banner>}
          {drafts.data?.length === 0 && notRead.length === 0 && <EmptyState title="Nothing waiting">Uploaded bills appear here once they are read.</EmptyState>}
          {(!!drafts.data?.length || notRead.length > 0) && (
            <div className="scrollpanel short" tabIndex={0} role="region" aria-label="Bills to check">
              <table className="ltable">
                <thead>
                  <tr>
                    <th scope="col">Invoice</th>
                    <th scope="col">Read</th>
                  </tr>
                </thead>
                <tbody>
                  {drafts.data?.map((d) => (
                    <tr key={d.id}>
                      <td>
                        <Link className="pname" to={`/b/${businessId}/purchases/${d.id}`}>
                          {d.doc_number ? `Invoice ${d.doc_number}` : "Invoice to type in"}
                        </Link>
                        <div className="sub2">
                          {d.supplier_gstin && <span className="num">{d.supplier_gstin}</span>}
                          {d.supplier_gstin ? " · " : ""}
                          {d.file_name}
                        </div>
                      </td>
                      <td>
                        {d.reader === "none" ? (
                          <span className="chip chip-warn">Couldn't read: type it in</span>
                        ) : readByAi(d.reader) ? (
                          <span className="chip chip-warn">Read by AI: check it</span>
                        ) : (
                          <span className="chip chip-ok">Read</span>
                        )}
                      </td>
                    </tr>
                  ))}
                  {notRead.map((f) => (
                    <tr key={f.id}>
                      <td>
                        {f.file_name}
                        <div className="sub2">{formatDateTimeIst(f.created_at)}</div>
                      </td>
                      <td>{f.status === "rejected" ? <span className="chip chip-bad">{f.reject_message ?? "We couldn't read this file."}</span> : <span className="chip">Being read…</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="panel" aria-labelledby={`confirmed-${purpose}`}>
          <div className="panel-h">
            <h2 id={`confirmed-${purpose}`}>Confirmed</h2>
          </div>
          {confirmed.isPending && <Loading query={confirmed} />}
          {confirmed.error && <Banner tone="error">{errorText(confirmed.error)}</Banner>}
          {confirmed.data?.length === 0 && (
            <EmptyState title={purpose === "resale" ? "No bills confirmed yet" : "No setup or business-use bills confirmed yet"}>
              Check a bill above and confirm it, and it moves here.
            </EmptyState>
          )}
          {!!confirmed.data?.length && (
            <div className="scrollpanel short" tabIndex={0} role="region" aria-label="Confirmed bills">
              <table className="ltable">
                <thead>
                  <tr>
                    <th scope="col">Invoice</th>
                    <th scope="col">Date</th>
                    <th scope="col" className="r">
                      Tax
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {confirmed.data.map((c) => (
                    <tr key={c.review_id}>
                      <td>
                        <Link className="pname num" to={`/b/${businessId}/purchase-invoices/${c.review_id}`}>
                          {c.doc_number}
                        </Link>
                        <div className="sub2">
                          {c.supplier_name ?? c.supplier_gstin} · {c.line_count} line{c.line_count === 1 ? "" : "s"}
                          {c.reverse_charge ? " · Reverse charge" : ""}
                          {c.received_on ? ` · Received ${formatDate(c.received_on)}` : ""}
                        </div>
                      </td>
                      <td className="num">{formatDate(c.doc_date)}</td>
                      <td className="r num">{formatRupees(c.tax_total ?? "0")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
