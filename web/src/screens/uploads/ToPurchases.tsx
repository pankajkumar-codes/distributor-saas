import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Fragment, useId, useState } from "react";
import { Link } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { perFile } from "../../api/fewAtOnce";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Panel } from "../filing/ledger";
import { PreviewButton } from "../preview/PreviewButton";
import { purchasesKey, sectionPath, type Purpose } from "../purchases/usePurchases";
import type { Upload } from "./sections";
import { shownName } from "./useBundle";
import { uploadsKey } from "./useUpload";

const WORDS: Record<Purpose, string> = { resale: "Goods to sell", business_use: "Setup and business use", marketplace_fees: "Marketplace fees" };
const STANDS: Record<NonNullable<Upload["purchase"]>["state"], { text: string; go: string }> = {
  reading: { text: "In Purchase invoices, being read.", go: "See it" },
  to_check: { text: "In Purchase invoices. It counts once you check and confirm it there.", go: "Check it" },
  confirmed: { text: "In Purchase invoices and confirmed, so it is in your GSTR-2B check.", go: "See it" },
  noted: { text: "In Purchase invoices, recorded as a supplier note.", go: "See it" },
  not_read: { text: "In Purchase invoices, but it couldn't be read there.", go: "See why" },
  discarded: { text: "You left it out in Purchase invoices, so it isn't counted.", go: "Open Purchase invoices" },
};
const inPurchases = sectionPath;

/** A marketplace's bill for its own fees (D-226): it goes under Marketplace fees by itself, so no section is asked for. */
const isFee = (u: Pick<Upload, "reject_reason">) => u.reject_reason === "bill_marketplace_fee";

/** Without a purpose the server files it: a marketplace's fee bill under Marketplace fees. */
const add = (businessId: string, uploadId: string, purpose?: Purpose) =>
  call(() => api.POST("/api/v1/b/{business_id}/uploads/{upload_id}/to-purchases", { params: { path: { business_id: businessId, upload_id: uploadId } }, body: purpose ? { purpose } : {} }));

/** Both lists change: the file says where it went, and Purchase invoices has a new bill. */
function useRefresh(businessId: string) {
  const queryClient = useQueryClient();
  return () => Promise.all([queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) }), queryClient.invalidateQueries({ queryKey: purchasesKey(businessId) })]);
}

/** Which section a bill goes to. Nothing is chosen for the seller (#956): a wrong section is easy to miss and slow to put right. */
function PurposeSelect({ label, value, onChange, disabled, missing, prompt = "Choose what it is for…" }: { label: string; value: Purpose | ""; onChange: (p: Purpose | "") => void; disabled: boolean; missing: boolean; prompt?: string }) {
  const id = useId();
  return (
    <span className="purpose">
      <select aria-label={label} aria-invalid={missing || undefined} aria-describedby={missing ? id : undefined} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as Purpose | "")}>
        <option value="">{prompt}</option>
        <option value="resale">{WORDS.resale}</option>
        <option value="business_use">{WORDS.business_use}</option>
        <option value="marketplace_fees">{WORDS.marketplace_fees}</option>
      </select>
      {missing && (
        <span id={id} className="error" role="alert">
          Choose what it is for first.
        </span>
      )}
    </span>
  );
}

/**
 * One bill found among the uploaded files (#905), such as a marketplace's fee invoice: its GST is credit to claim, so it
 * can be added to Purchase invoices, as goods to sell or as setup and business use (#946). Once there, the row says how it
 * stands. A photo or scan Kartaa couldn't read is added when the seller says it is a bill (#951).
 */
export function ToPurchases({ businessId, upload, canUpload }: { businessId: string; upload: Pick<Upload, "id" | "file_name" | "reject_reason" | "can_add_to_purchases" | "purchase">; canUpload: boolean }) {
  const [purpose, setPurpose] = useState<Purpose | "">("");
  const [asked, setAsked] = useState(false);
  const refresh = useRefresh(businessId);
  const move = useMutation<{ purpose: Purpose }, ApiError, Purpose | undefined>({ mutationFn: (to) => add(businessId, upload.id, to), onSuccess: refresh });
  const fee = isFee(upload);
  if (upload.purchase) {
    const at = STANDS[upload.purchase.state];
    return (
      <p className="why">
        {at.text} <Link to={inPurchases(businessId, upload.purchase.purpose)}>{at.go}</Link>
      </p>
    );
  }
  if (!upload.can_add_to_purchases || !canUpload) return null;
  return (
    <div className="pad-x row-actions">
      {move.isSuccess ? (
        <span>
          Added to Purchases. <Link to={inPurchases(businessId, move.data.purpose)}>Check it in {WORDS[move.data.purpose]}</Link>
        </span>
      ) : (
        <>
          {!fee && <PurposeSelect label={`What ${upload.file_name} was bought for`} value={purpose} disabled={move.isPending} onChange={setPurpose} missing={asked && !purpose} />}{" "}
          <Button type="button" variant="secondary" className="btn-sm" busy={move.isPending} onClick={() => (fee || purpose ? move.mutate(purpose || undefined) : setAsked(true))}>
            {fee ? "Add to Marketplace fees" : isBill(upload) ? "Add to Purchases" : "It's a bill I received, add to Purchases"}
          </Button>
        </>
      )}
      {move.error && <Banner tone="error">{errorText(move.error)}</Banner>}
    </div>
  );
}

const isBill = (u: Pick<Upload, "reject_reason">) => u.reject_reason?.startsWith("bill_") ?? false;

/**
 * Two or more purchase bills found among these files and not in Purchase invoices yet (#951), added together. The ones
 * Kartaa recognised are ticked; a photo or scan it couldn't read is not, because only the seller knows what it is.
 */
export function BillsFound({ businessId, uploads, canUpload }: { businessId: string; uploads: Upload[]; canUpload: boolean }) {
  // A scan AI is reading, or read as one of the seller's sales, is not asked about here; its own row still offers it (#957).
  const waiting = uploads.filter((u) => u.can_add_to_purchases && u.ai?.state !== "reading" && u.ai?.looks !== "sale");
  const known = waiting.filter(isBill);
  const [changed, setChanged] = useState<Record<string, boolean>>({});
  const [purpose, setPurpose] = useState<Purpose | "">("");
  const [asked, setAsked] = useState(false);
  const refresh = useRefresh(businessId);
  const ticked = waiting.filter((u) => changed[u.id] ?? isBill(u));
  const fees = ticked.some(isFee);
  const ask = ticked.length === 0 || !ticked.every(isFee);
  const send = useMutation<{ added: number; failed: string[]; went: Purpose[] }, ApiError, Purpose | undefined>({
    mutationFn: async (to) => {
      const done = await Promise.allSettled(ticked.map((u) => perFile(() => add(businessId, u.id, isFee(u) ? undefined : to))));
      const added = done.flatMap((d) => (d.status === "fulfilled" ? [d.value.purpose] : []));
      return { added: added.length, went: [...new Set(added)], failed: done.flatMap((d, i) => (d.status === "rejected" ? [`${shownName(ticked[i].file_name)}: ${errorText(d.reason as ApiError)}`] : [])) };
    },
    onSettled: refresh,
  });
  if (!canUpload || (!send.data && waiting.length < 2)) return null;
  return (
    <Panel title={known.length > 0 || send.data ? "Purchase bills in your files" : "Are any of these purchase bills?"} className="bills-found">
      <div className="pad">
        {send.data && send.data.added > 0 && (
          <Banner>
            {send.data.added} {send.data.added === 1 ? "bill" : "bills"} added to Purchase invoices. {send.data.added === 1 ? "It counts" : "They count"} once you check and confirm {send.data.added === 1 ? "it" : "them"}.{" "}
            {send.data.went.map((p) => (
              <Fragment key={p}>
                <Link to={inPurchases(businessId, p)}>Check {WORDS[p]}</Link>{" "}
              </Fragment>
            ))}
          </Banner>
        )}
        {send.data?.failed.map((f) => (
          <Banner tone="error" key={f}>
            {f}
          </Banner>
        ))}
        {waiting.length > 0 && (
          <>
            <p className="hint">
              These are not sales. Add the bills you received to Purchase invoices, so their GST can be claimed and checked against GSTR-2B.
              {waiting.length > known.length && " Kartaa couldn't read the ones that aren't ticked: tick those that are bills you received."}
              {fees && " A marketplace's bills for its own fees go under Marketplace fees by themselves."}
            </p>
            <ul className="bill-ticks" aria-label="Files to add">
              {waiting.map((u) => (
                <li key={u.id}>
                  <label>
                    <input type="checkbox" checked={changed[u.id] ?? isBill(u)} disabled={send.isPending} onChange={(e) => setChanged({ ...changed, [u.id]: e.target.checked })} /> <span>{shownName(u.file_name)}{u.inside && <span className="hint"> holds {shownName(u.inside)}</span>}</span>
                  </label>
                  <PreviewButton businessId={businessId} source={{ of: "upload", id: u.id }} name={u.inside ?? u.file_name} label="Preview" />
                </li>
              ))}
            </ul>
            <div className="row-actions">
              {ask && <PurposeSelect label={fees ? "What the other bills were for" : "What these bills were for"} value={purpose} disabled={send.isPending} onChange={setPurpose} missing={asked && !purpose} prompt={fees ? "Choose what the others are for…" : undefined} />}
              <Button type="button" className="btn-sm" busy={send.isPending} disabled={ticked.length === 0} onClick={() => (purpose || !ask ? send.mutate(purpose || undefined) : setAsked(true))}>
                Add {ticked.length} to Purchases
              </Button>
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}
