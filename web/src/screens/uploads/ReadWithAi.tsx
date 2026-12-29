import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ownAiKey, useAiReadsLeft, useOwnAiStatus } from "../ownai/useOwnAi";
import type { Upload } from "./sections";
import { uploadsKey } from "./useUpload";

const AT_ONCE = 100; // the server's most for one request

/** Who reads a scan, said before a file is chosen (#957), on the upload of your own invoices and of a zip. */
export function AiNote({ businessId }: { businessId: string }) {
  const on = useOwnAiStatus(businessId).data === true;
  if (!on) return null;
  return <p className="hint ai-note">Scans you upload are read by AI inside AWS in India, and are not used to train it. Nothing it reads counts until you check it.</p>;
}

function useAskAi(businessId: string) {
  const queryClient = useQueryClient();
  return useMutation<{ sent: number }, ApiError, string[]>({
    mutationFn: (ids) => call(() => api.POST("/api/v1/b/{business_id}/uploads/ask-ai", { params: { path: { business_id: businessId } }, body: { upload_ids: ids.slice(0, AT_ONCE) } })),
    onSettled: () => Promise.all([queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) }), queryClient.invalidateQueries({ queryKey: [...ownAiKey(businessId), "status"] })]),
  });
}

/** What the seller can do with a scan or photo AI reads (#957): check each invoice found, type it in, or ask AI. */
export function OnAi({ businessId, upload, canUpload }: { businessId: string; upload: Upload; canUpload: boolean }) {
  const ask = useAskAi(businessId);
  const at = upload.ai;
  if (!at || (at.drafts.length === 0 && !at.can_ask)) return null;
  const typed = at.state === "not_read";
  return (
    <div className="row-actions">
      {at.drafts.map((d, i) => (
        <Link key={d.id} className={`btn btn-sm ${typed ? "btn-secondary" : "btn-primary"}`} to={`/b/${businessId}/uploads/ai/${d.id}`}>
          {typed ? "Type it in" : d.doc_number ? `Check invoice ${d.doc_number}` : at.drafts.length > 1 ? `Check invoice ${i + 1}` : "Check this invoice"}
        </Link>
      ))}
      {canUpload && at.can_ask && (
        <Button type="button" variant="secondary" className="btn-sm" busy={ask.isPending} onClick={() => ask.mutate([upload.id])}>
          {typed ? "Ask AI to read it again" : "Read with AI"}
        </Button>
      )}
      {ask.error && <Banner tone="error">{errorText(ask.error)}</Banner>}
    </div>
  );
}

/** The scans waiting for the seller to ask (#957): one button for all, with what it takes from the month's limit. */
export function AskForAll({ businessId, waiting }: { businessId: string; waiting: Upload[] }) {
  const ask = useAskAi(businessId);
  const left = useAiReadsLeft(businessId, waiting.length > 0).data;
  if (waiting.length === 0) return null;
  const n = Math.min(waiting.length, AT_ONCE);
  const scans = (k: number) => `${k} ${k === 1 ? "scan" : "scans"}`;
  return (
    <div className="issue">
      <span className="ic" aria-hidden="true">
        !
      </span>
      <div className="tx">
        <b>
          {scans(waiting.length)} {waiting.length === 1 ? "waits" : "wait"} for you to ask AI
        </b>
        <span>
          Each one uses a read from this month's limit.{left !== undefined && ` ${left} ${left === 1 ? "read is" : "reads are"} left.`}
        </span>
        {ask.error && <Banner tone="error">{errorText(ask.error)}</Banner>}
      </div>
      <Button type="button" variant="secondary" className="btn-sm" busy={ask.isPending} disabled={left === 0} onClick={() => ask.mutate(waiting.map((u) => u.id))}>
        Read {scans(n)} with AI
      </Button>
    </div>
  );
}
