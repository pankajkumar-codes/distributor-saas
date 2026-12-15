import { useState } from "react";
import { Link } from "react-router-dom";

import { errorText } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { FILE_MAX, fileProblem } from "../../kit/limits";
import { Panel } from "../filing/ledger";
import { shrinkPhoto } from "../purchases/shrinkPhoto";
import { useAiFiles, useOpenAiDrafts, useOwnAiStatus, useSendAiFile } from "./useOwnAi";
import { FilePicker } from "../../kit/FilePicker";

type Props = { businessId: string; canUpload: boolean };

/**
 * #732: photos, scans and PDFs of the seller's own invoices made outside Kartaa, read by AI. Shown only while the
 * switch is on (or the demo's practice reader is). Each invoice found waits here until the seller checks it; nothing
 * reaches a return before that.
 */
export function OwnAiCard({ businessId, canUpload }: Props) {
  const status = useOwnAiStatus(businessId);
  const on = status.data === true;
  const files = useAiFiles(businessId, on);
  const drafts = useOpenAiDrafts(businessId, on);
  const send = useSendAiFile(businessId);
  const [pickProblem, setPickProblem] = useState<string>();
  if (!on) return null;
  // #738: an empty or too-big file is refused here, before anything is sent; the server checks again.
  const sendChecked = (file: File) => {
    const wrong = fileProblem(file, { maxBytes: FILE_MAX.file });
    setPickProblem(wrong);
    if (!wrong) send.mutate(file);
  };
  const reading = files.data?.filter((f) => f.status === "pending" || f.status === "received") ?? [];
  const rejected = files.data?.filter((f) => f.status === "rejected").slice(0, 3) ?? [];
  const waiting = drafts.data ?? [];
  return (
    <Panel
      title="Photos and scans of your invoices (read by AI)"
      aside={waiting.length > 0 ? <span className="chip chip-warn">{waiting.length} to check</span> : undefined}
    >
      <p className="pad-x hint">
        For invoices you made outside Kartaa. AI reads each invoice and you check it against the paper. Only invoices you confirm go into your
        return.
      </p>
      {canUpload && (
        <div className="field upload-box pad-x">
          <label htmlFor="own-ai-file">Choose a photo, scan or PDF</label>
          <FilePicker
            id="own-ai-file"
            accept=".pdf,.jpg,.jpeg,.png,.heic,application/pdf,image/*"
            disabled={send.isPending}
            onChange={async (e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) sendChecked(await shrinkPhoto(file));
            }}
          />
          <label className="btn btn-secondary" htmlFor="own-ai-camera">
            Take a photo of the invoice
          </label>
          <input
            id="own-ai-camera"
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
          {send.isPending && <p aria-busy="true">Sending…</p>}
          {pickProblem && <Banner tone="error">{pickProblem}</Banner>}
          {send.error && <Banner tone="error">{errorText(send.error)}</Banner>}
        </div>
      )}
      {reading.length > 0 && <p className="pad-x" aria-busy="true">Reading {reading.length === 1 ? "1 file" : `${reading.length} files`}…</p>}
      {rejected.map((f) => (
        <p key={f.id} className="pad-x hint">
          {f.file_name}: {f.reject_message}
        </p>
      ))}
      {waiting.length > 0 && (
        <ul className="list files" aria-label="Invoices to check">
          {waiting.map((d) => (
            <li key={d.id}>
              <Link to={`/b/${businessId}/uploads/ai/${d.id}`}>
                {d.doc_number ? `Invoice ${d.doc_number}` : `${d.file_name}, invoice ${d.ordinal}`}
              </Link>{" "}
              <span className="hint">{d.reader === "none" ? "type it in" : "check it"}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
