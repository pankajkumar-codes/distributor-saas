import { useQueries } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { Panel } from "../filing/ledger";
import { AddAllReady } from "./AddAllReady";
import { AskForAll } from "./ReadWithAi";
import { ReturnLinks } from "./AddToReturns";
import { inReturns as isInReturns, needsLook, settled, uploadsPath, type Upload } from "./sections";
import { bandPath, confirmCheckQuery, needsBand } from "./useConfirmRun";
import { runQuery } from "./useHeldRows";

const LISTED = 5;

/** What the seller sees before any file is here, and what the page is about: three steps, the last one being the one that counts. */
export function UploadSteps() {
  return (
    <ol className="upload-steps" aria-label="How it works">
      <li>
        <b>Add your files</b>
        <span>The month's report from each marketplace, and your own invoices.</span>
      </li>
      <li>
        <b>Kartaa reads them</b>
        <span>It tells you if something needs you.</span>
      </li>
      <li>
        <b>Add them to your returns</b>
        <span>A sale counts in GSTR-1 only after this step.</span>
      </li>
    </ol>
  );
}

const files = (n: number) => `${n} ${n === 1 ? "file" : "files"}`;

type Need = { key: string; name: string; why: string; to?: string; go?: string };

/**
 * Where all the files stand, across every page (#937, #949), or on one of them: how many are ready with one button for all of them, which need the
 * seller and why, and, once nothing is waiting, the returns they went into. The server's own checks decide each of these;
 * the lists show the same answers file by file (one request each, shared).
 */
export function NextSteps({ businessId, uploads: every, canUpload, onItsPage = false }: { businessId: string; uploads: Upload[]; canUpload: boolean; onItsPage?: boolean }) {
  const uploads = every.filter((u) => !u.repeat_of); // a duplicate waits for nothing and adds nothing (#949)
  const waiting = uploads.flatMap((u) => (u.status === "parsed" ? (u.staged_run_ids ?? []).map((id) => ({ id, upload: u })) : []));
  const added = uploads.flatMap((u) => (u.status === "parsed" ? (u.run_ids ?? []).filter((id) => !u.staged_run_ids?.includes(id)) : []));
  const addedFiles = uploads.filter(isInReturns).length;
  const checks = useQueries({ queries: waiting.map(({ id }) => ({ ...confirmCheckQuery(businessId, id), enabled: canUpload })) });
  const inReturns = useQueries({ queries: added.map((id) => runQuery(businessId, id)) });
  if (uploads.length === 0) return null;

  const reading = uploads.filter((u) => !settled(u)).length;
  const checking = canUpload && checks.some((c) => c.isPending);
  const ready = waiting.filter((_, i) => {
    const c = checks[i].data;
    return c && c.can_confirm && c.included > 0 && c.changed === 0;
  });
  const needs: Need[] = [];
  const see = (u: Upload) => (onItsPage ? {} : { to: uploadsPath(businessId, u.section), go: "See it" }); // the file is listed on its own page (#949)
  // One answer in Settings clears all of these, so they are one line, not one per file.
  const band = new Set(waiting.filter((_, i) => checks[i].data && needsBand(checks[i].data!)).map((w) => w.upload.id)).size;
  if (band > 0) needs.push({ key: "band", name: `${files(band)} ${band === 1 ? "needs" : "need"} last year's turnover band`, why: "It decides how many digits an HSN code must have.", to: bandPath(businessId), go: "Set it" });
  waiting.forEach(({ id, upload }, i) => {
    const c = checks[i].data;
    if (!c || (c.can_confirm && c.changed === 0)) return;
    if (needsBand(c) && c.blockers.length === 1) return;
    const held = c.blockers.find((b) => b.code === "rows_undecided");
    const why = held
      ? `${held.count} held ${held.count === 1 ? "row needs" : "rows need"} your decision.`
      : (c.blockers[0]?.label ?? `${c.changed} ${c.changed === 1 ? "row has" : "rows have"} changed since an earlier file. Choose which to keep, on the file itself.`);
    needs.push({ key: id, name: upload.file_name, why, ...(held ? { to: `/b/${businessId}/uploads/runs/${id}/held`, go: "Decide" } : see(upload)) });
  });
  const unasked = canUpload ? uploads.filter((u) => u.ai?.state === "not_asked") : [];
  for (const u of needsLook(uploads)) {
    if (unasked.includes(u)) continue; // one line for all of them (#957)
    const draft = u.ai?.drafts[0];
    if (u.ai) {
      needs.push({ key: u.id, name: u.file_name, why: u.ai.message, ...(draft ? { to: `/b/${businessId}/uploads/ai/${draft.id}`, go: u.ai.state === "to_check" ? "Check it" : "Type it in" } : see(u)) });
      continue;
    }
    needs.push({ key: u.id, name: u.file_name, why: u.warnings?.length ? u.warnings.join(" ") : u.reject_message || "Kartaa couldn't read this file.", ...see(u) });
  }

  const months = [...new Set(inReturns.flatMap((r) => r.data?.months ?? []))].sort();
  const nothingReady = !reading && !checking && ready.length === 0;
  if (nothingReady && addedFiles === 0 && needs.length === 0 && unasked.length === 0) return null; // only bills or side files: an empty panel says nothing (#956)
  return (
    <Panel title="What to do next" className="next-steps">
      <div role="status">
        {reading > 0 && (
          <div className="issue">
            <span className="ic" aria-hidden="true">
              …
            </span>
            <div className="tx">
              <b>Reading {files(reading)}</b>
              <span>You can leave this page; it keeps going.</span>
            </div>
          </div>
        )}
        {ready.length > 0 && (
          <div className="issue ok">
            <span className="ic" aria-hidden="true">
              ✓
            </span>
            <div className="tx">
              <b>{files(new Set(ready.map((r) => r.upload.id)).size)} ready to add to your returns</b>
              <span>{ready.length === 1 ? "Its" : "Their"} sales are not in your GSTR-1 yet.</span>
            </div>
          </div>
        )}
        {nothingReady && addedFiles > 0 && (
          <div className="issue ok">
            <span className="ic" aria-hidden="true">
              ✓
            </span>
            <div className="tx">
              <b>{needs.length + unasked.length === 0 ? "Everything you added is in your returns" : `${files(addedFiles)} ${addedFiles === 1 ? "is" : "are"} in your returns`}</b>
              {needs.length + unasked.length === 0 && <span>Add the next report when you have it.</span>}
            </div>
            <ReturnLinks businessId={businessId} months={months} />
          </div>
        )}
      </div>
      {canUpload && <AddAllReady businessId={businessId} runs={ready.map((r) => ({ id: r.id, file: r.upload.id, name: r.upload.file_name }))} />}
      <AskForAll businessId={businessId} waiting={unasked} />
      {needs.slice(0, LISTED).map((n) => (
        <div className="issue" key={n.key}>
          <span className="ic" aria-hidden="true">
            !
          </span>
          <div className="tx">
            <b>{n.name}</b>
            <span>{n.why}</span>
          </div>
          {n.to && <Link to={n.to}>{n.go}</Link>}
        </div>
      ))}
      {needs.length > LISTED && <p className="pad hint">And {files(needs.length - LISTED)} more, in {onItsPage ? "the list below" : "their own pages"}.</p>}
    </Panel>
  );
}
