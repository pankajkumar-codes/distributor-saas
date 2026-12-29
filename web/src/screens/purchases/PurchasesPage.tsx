import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { canUpload, canViewPurchases, canViewReturns } from "../../auth/roles";
import { useMyBusinesses } from "../../auth/useMyBusinesses";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { EmptyState } from "../../kit/EmptyState";
import { FILE_MAX, fileProblem } from "../../kit/limits";
import { NotFound } from "../../kit/NotFound";
import { Pager } from "../../kit/Pager";
import { ListScroll, SortSelect, SortTh } from "../../kit/SortableTable";
import { useUrlPage, useUrlSort } from "../../kit/lists";
import { TopBar } from "../../kit/TopBar";
import { PageHead } from "../../kit/PageHead";
import { Tabs } from "../../kit/Tabs";
import { formatDate, formatDateTimeIst } from "../../format/dates";
import { formatRupees } from "../../format/money";
import { PURPOSES, PURPOSE_NAME, readByAi, useConfirmedPurchases, useMovePurchaseFiles, useOpenDrafts, usePurchaseFiles, useSendPurchaseFiles, type Draft, type Purpose } from "./usePurchases";
import { NoAccess } from "../../kit/NoAccess";
import { PreviewButton } from "../preview/PreviewButton";
import { shrinkPhoto } from "./shrinkPhoto";
import { Loading } from "../../kit/Loading";
import { useGstr2bAvailable } from "../gstr2b/useGstr2b";
import { FilePicker } from "../../kit/FilePicker";

const SORTS = [
  { key: "number", label: "Invoice" },
  { key: "date", label: "Date" },
  { key: "tax", label: "Tax" },
] as const;
const SORT_KEYS = SORTS.map((s) => s.key);
const UPLOAD_TEXT: Record<Purpose, { label: string; hint: string }> = {
  resale: {
    label: "Choose a bill for goods you'll sell (PDF, JPG, PNG or HEIC)",
    hint: "Confirming adds the products. If you track stock, it also adds their quantity, and a product you already have just gets the new quantity.",
  },
  business_use: {
    label: "Choose a bill for your business's own use (PDF, JPG, PNG or HEIC)",
    hint: "Laptops, furniture, rent, your CA's fees. Nothing is added to your products or stock. The tax shows on your GSTR-3B worksheet.",
  },
  marketplace_fees: {
    label: "Choose a marketplace's fee invoice (PDF, JPG, PNG or HEIC)",
    hint: "The invoices Amazon, Flipkart or Meesho send you for their fees and charges. Nothing is added to your products or stock. The tax shows on your GSTR-3B worksheet.",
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
  const allowed = Boolean(business && canViewPurchases(business));
  const at = Math.max(0, PURPOSES.indexOf(params.get("section") as Purpose));
  const goodsOpen = useOpenDrafts(businessId, "resale", allowed);
  const useOpen = useOpenDrafts(businessId, "business_use", allowed);
  const feesOpen = useOpenDrafts(businessId, "marketplace_fees", allowed);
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
  const waiting = [goodsOpen.data?.length ?? 0, useOpen.data?.length ?? 0, feesOpen.data?.length ?? 0];
  const open = (i: number) =>
    setParams((prev) => {
      const out = new URLSearchParams(prev);
      if (i > 0) out.set("section", PURPOSES[i]);
      else out.delete("section");
      out.delete("page"); // the other section has its own pages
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
          <Link className="btn btn-secondary" to={`/b/${businessId}/purchase-notes`}>
            Supplier notes
          </Link>
          {canViewReturns(business) && (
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
  const [params, setParams] = useSearchParams();
  const { page, setPage, per, setPer } = useUrlPage(params, setParams);
  const sorting = useUrlSort(params, setParams, SORT_KEYS, "-date");
  const { sort } = sorting;
  const confirmed = useConfirmedPurchases(businessId, purpose, { page, per, sort });
  const bills = confirmed.data?.invoices ?? [];
  const send = useSendPurchaseFiles(businessId, purpose);
  const [pickProblems, setPickProblems] = useState<string[]>([]);
  // #738: an empty or too-big file is refused here, before anything is sent; the server checks again.
  const sendChecked = (picked: File[]) => {
    const wrong = picked.map((file) => fileProblem(file, { maxBytes: FILE_MAX.file }));
    setPickProblems(wrong.flatMap((w, i) => (w ? [picked.length > 1 ? `${picked[i].name}: ${w}` : w] : [])));
    const good = picked.filter((_, i) => !wrong[i]);
    if (good.length > 0) send.mutate(good);
  };
  const notRead = files.data?.filter((f) => f.status === "rejected" || f.status === "pending" || f.status === "received") ?? [];
  // #954: bills not confirmed yet can be ticked and moved to another section; a file's bills move together.
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const shownFiles = new Set([...(drafts.data ?? []).map((d) => d.file_id), ...notRead.map((f) => f.id)]);
  const ticked = [...picked].filter((id) => shownFiles.has(id));
  const tick = (fileId: string, on: boolean) =>
    setPicked((was) => {
      const next = new Set(was);
      if (on) next.add(fileId);
      else next.delete(fileId);
      return next;
    });
  const tickCell = (fileId: string, name: string) =>
    mayUpload && (
      <td className="tick" data-label="">
        <input type="checkbox" aria-label={`Tick ${name}`} checked={picked.has(fileId)} onChange={(e) => tick(fileId, e.target.checked)} />
      </td>
    );
  const inputId = `purchase-file-${purpose}`;
  return (
    <>
      {mayUpload && (
        <section className="panel pad" aria-label="Upload">
          <div className="field upload-box">
            <label htmlFor={inputId}>{UPLOAD_TEXT[purpose].label}</label>
            <FilePicker
              id={inputId}
              multiple
              accept=".pdf,.jpg,.jpeg,.png,.heic,application/pdf,image/*"
              disabled={send.isPending}
              onChange={(e) => {
                const files = [...(e.target.files ?? [])];
                e.target.value = "";
                if (files.length > 0) sendChecked(files);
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
                if (file) sendChecked([await shrinkPhoto(file)]);
              }}
            />
            <p className="hint">{UPLOAD_TEXT[purpose].hint}</p>
            {send.isPending && <p aria-busy="true">Sending…</p>}
            {pickProblems.map((p) => (
              <Banner tone="error" key={p}>
                {p}
              </Banner>
            ))}
            {send.data?.map((f) => (
              <Banner tone="error" key={f.name}>
                {(send.variables?.length ?? 0) > 1 ? `${f.name}: ` : ""}
                {errorText(f.error)}
              </Banner>
            ))}
          </div>
        </section>
      )}

      <div className="cols2">
        <section className="panel" aria-labelledby={`to-check-${purpose}`}>
          <div className="panel-h">
            <h2 id={`to-check-${purpose}`}>To check</h2>
            {!!drafts.data?.length && <span className="chip chip-warn">{drafts.data.length}</span>}
          </div>
          {mayUpload && <FeeSuggestion businessId={businessId} drafts={drafts.data ?? []} />}
          {drafts.isPending && <Loading query={drafts} />}
          {drafts.error && <Banner tone="error">{errorText(drafts.error)}</Banner>}
          {files.error && <Banner tone="error">{errorText(files.error)}</Banner>}
          {drafts.data?.length === 0 && notRead.length === 0 && <EmptyState title="Nothing waiting">Uploaded bills appear here once they are read.</EmptyState>}
          {(!!drafts.data?.length || notRead.length > 0) && (
            <div className="scrollpanel short" tabIndex={0} role="region" aria-label="Bills to check">
              <table className="rowcards ltable">
                <thead>
                  <tr>
                    {mayUpload && (
                      <th scope="col">
                        <span className="visually-hidden">Tick</span>
                      </th>
                    )}
                    <th scope="col">Invoice</th>
                    <th scope="col">Read</th>
                  </tr>
                </thead>
                <tbody>
                  {drafts.data?.map((d) => (
                    <tr key={d.id}>
                      {tickCell(d.file_id, d.doc_number ? `invoice ${d.doc_number}` : d.file_name)}
                      <td data-label="Invoice">
                        <Link className="pname" to={`/b/${businessId}/purchases/${d.id}`}>
                          {d.doc_number ? `Invoice ${d.doc_number}` : "Invoice to type in"}
                        </Link>
                        <div className="sub2">
                          {d.supplier_gstin && <span className="num">{d.supplier_gstin}</span>}
                          {d.supplier_gstin ? " · " : ""}
                          {d.file_name} <PreviewButton businessId={businessId} source={{ of: "purchase-file", id: d.file_id }} name={d.file_name} label="Preview" inRow />
                        </div>
                      </td>
                      <td data-label="Read">
                        {d.already_confirmed ? (
                          <span className="chip chip-info">Duplicate: already confirmed</span>
                        ) : d.reader === "none" ? (
                          <span className="chip chip-warn">Couldn't read: type it in</span>
                        ) : readByAi(d.reader) ? (
                          <span className="chip chip-warn">Read by AI: check it</span>
                        ) : d.unclear.length > 0 || d.lines.length === 0 || d.lines.some((l) => l.unclear.length > 0) ? (
                          <span className="chip chip-warn">Partly read: check it</span>
                        ) : (
                          <span className="chip chip-ok">Read</span>
                        )}
                      </td>
                    </tr>
                  ))}
                  {notRead.map((f) => (
                    <tr key={f.id}>
                      {tickCell(f.id, f.file_name)}
                      <td data-label="Invoice">
                        {f.file_name}
                        <div className="sub2">{formatDateTimeIst(f.created_at)} <PreviewButton businessId={businessId} source={{ of: "purchase-file", id: f.id }} name={f.file_name} label="Preview" inRow /></div>
                      </td>
                      <td data-label="Read">{f.status === "rejected" ? <span className="chip chip-bad">{f.reject_message ?? "We couldn't read this file."}</span> : <span className="chip">Being read…</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {mayUpload && (!!drafts.data?.length || notRead.length > 0) && (
            <MoveBills key={purpose} businessId={businessId} from={purpose} fileIds={ticked} onMoved={() => setPicked(new Set())} />
          )}
        </section>

        <section className="panel" aria-labelledby={`confirmed-${purpose}`}>
          <div className="panel-h">
            <h2 id={`confirmed-${purpose}`}>Confirmed</h2>
            {bills.length > 0 && <SortSelect options={SORTS} state={sorting} />}
          </div>
          {confirmed.isPending && <Loading query={confirmed} />}
          {confirmed.error && <Banner tone="error">{errorText(confirmed.error)}</Banner>}
          {confirmed.data && bills.length === 0 && page === 0 && (
            <EmptyState title={{ resale: "No bills confirmed yet", business_use: "No setup or business-use bills confirmed yet", marketplace_fees: "No marketplace fee bills confirmed yet" }[purpose]}>
              Check a bill above and confirm it, and it moves here.
            </EmptyState>
          )}
          {confirmed.data && bills.length === 0 && page > 0 && <p className="empty">No more bills.</p>}
          {bills.length > 0 && (
            <ListScroll at={`${page} ${per} ${sort}`}>
              <table className="rowcards ltable">
                <thead>
                  <tr>
                    <SortTh column="number" state={sorting}>Invoice</SortTh>
                    <SortTh column="date" state={sorting}>Date</SortTh>
                    <SortTh column="tax" state={sorting} right>Tax</SortTh>
                  </tr>
                </thead>
                <tbody>
                  {bills.map((c) => (
                    <tr key={c.review_id}>
                      <td data-label="Invoice">
                        <Link className="pname num" to={`/b/${businessId}/purchase-invoices/${c.review_id}`}>
                          {c.doc_number}
                        </Link>
                        <div className="sub2">
                          {c.supplier_name ?? c.supplier_gstin} · {c.line_count} line{c.line_count === 1 ? "" : "s"}
                          {c.reverse_charge ? " · Reverse charge" : ""}
                          {c.received_on ? ` · Received ${formatDate(c.received_on)}` : ""}
                          {" "}<PreviewButton businessId={businessId} source={{ of: "purchase-invoice", id: c.review_id }} name={`Bill ${c.doc_number}`} label="Preview" inRow />
                        </div>
                      </td>
                      <td data-label="Date" className="num">{formatDate(c.doc_date)}</td>
                      <td data-label="Tax" className="r num">{formatRupees(c.tax_total ?? "0")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </ListScroll>
          )}
          {(bills.length > 0 || page > 0) && confirmed.data && (
            <Pager page={page} size={per} onSize={setPer} shown={bills.length} hasMore={confirmed.data.has_more} noun="bills" onPage={setPage} />
          )}
        </section>
      </div>
    </>
  );
}

/** #954: moves the ticked bills, not confirmed yet, to another section. A goods bill then adds its products when confirmed. */
/**
 * D-226: bills not confirmed yet whose supplier is a marketplace on the fee list (by PAN) are offered a move to
 * Marketplace fees in one press. Only a suggestion: the seller may leave them where they are, and nothing about the
 * tax credit changes with the section.
 */
function FeeSuggestion({ businessId, drafts }: { businessId: string; drafts: Draft[] }) {
  const move = useMovePurchaseFiles(businessId);
  const fileIds = [...new Set(drafts.filter((d) => d.suggested_purpose === "marketplace_fees").map((d) => d.file_id))];
  if (fileIds.length === 0) return move.error ? <Banner tone="error">{errorText(move.error)}</Banner> : null;
  const n = fileIds.length === 1 ? "1 bill looks" : `${fileIds.length} bills look`;
  return (
    <div className="pad">
      <Banner>
        {n} like a marketplace's fee invoice (Amazon, Flipkart or Meesho). They belong under {PURPOSE_NAME.marketplace_fees}. Moving them changes no tax figure.{" "}
        <Button type="button" variant="secondary" className="btn-sm" busy={move.isPending} onClick={() => move.mutate({ fileIds, purpose: "marketplace_fees" })}>
          Move {fileIds.length === 1 ? "it" : "them"} to {PURPOSE_NAME.marketplace_fees}
        </Button>
      </Banner>
      {move.error && <Banner tone="error">{errorText(move.error)}</Banner>}
    </div>
  );
}

function MoveBills({ businessId, from, fileIds, onMoved }: { businessId: string; from: Purpose; fileIds: string[]; onMoved: () => void }) {
  const others = PURPOSES.filter((p) => p !== from);
  const [to, setTo] = useState<Purpose>(others[0]);
  const move = useMovePurchaseFiles(businessId);
  const n = fileIds.length;
  return (
    <div className="pad move-bills">
      <div className="row-actions">
        {others.length > 1 && (
          <select aria-label="Move to" value={to} onChange={(e) => setTo(e.target.value as Purpose)}>
            {others.map((p) => (
              <option key={p} value={p}>
                {PURPOSE_NAME[p]}
              </option>
            ))}
          </select>
        )}
        <Button type="button" variant="secondary" className="btn-sm" disabled={n === 0} busy={move.isPending}
          onClick={() => move.mutate({ fileIds, purpose: to }, { onSuccess: onMoved })}>
          {n === 0 ? `Tick bills to move them to ${PURPOSE_NAME[to]}` : `Move ${n === 1 ? "1 bill" : `${n} bills`} to ${PURPOSE_NAME[to]}`}
        </Button>
      </div>
      {move.isSuccess && n === 0 && <p className="hint" role="status">Moved. They are now under {PURPOSE_NAME[to]}, still to check.</p>}
      {move.error && <Banner tone="error">{errorText(move.error)}</Banner>}
    </div>
  );
}
