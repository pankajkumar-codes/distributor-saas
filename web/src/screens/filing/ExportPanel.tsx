import { Link } from "react-router-dom";

import { errorText } from "../../api/errors";
import { GATE_REASON_TEXT } from "../periodfiles/useGate";
import { MembersOnly } from "../../kit/SupportView";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { useExportStatus, useStartExport, type ExportStatus } from "./export";
import { PlanNotice } from "./PlanNotice";
import type { ReturnDetail } from "./returns";

/** What a person reads for each reason the file could not be made (the job's code). */
const FAILED: Record<string, string> = {
  changed_during_export: "The return changed while the file was being made. Check it and try again.",
  not_ready: "The return is no longer ready. Look at the items above and try again.",
  nothing_to_file: "There is nothing in this return to put in a file.",
  not_renderable: "We can't make a file for this kind of return yet.",
  file_too_large: "The file came out too large for the portal. Contact support.",
  not_allowed: "Your role can't make this file.",
};

/** What the file holds, how to use it and what it does not say: shared by a new file and a kept one. */
export function FileResult({ file, title }: { file: ExportStatus; title: string }) {
  return (
    <div className="stack">
      <p>
        <b>{title}</b>
      </p>
      <ul>
        {file.files.map((f) => (
          <li key={f.part}>
            <a href={f.url} download>
              {file.files.length === 1 ? "Download the file" : `Download part ${f.part} of ${file.files.length}`}
            </a>{" "}
            <span className="hint">
              {f.rows === 1 ? "1 row" : `${f.rows} rows`}. This link works for a minute; ask again if it has expired.
            </span>
          </li>
        ))}
      </ul>
      {file.ready_to_upload ? (
        <Banner>This file has been checked against the GST portal.</Banner>
      ) : (
        <Banner tone="error">
          {file.portal_tested
            ? "Not every table in this file has been checked against the GST portal."
            : "This file has not been through the GST portal yet."}{" "}
          Upload it there and check what the portal says before you rely on it.
          {file.unverified_tables.length > 0 && <> We are least sure of these tables: {file.unverified_tables.map(unverifiedLabel).join(", ")}.</>}
        </Banner>
      )}
      {file.not_in_file.length > 0 && (
        <p className="hint">
          Not in this file, so enter on the portal: {file.not_in_file.join("; ")}.
        </p>
      )}
    </div>
  );
}

/** A table name as the portal shows it; "quarterly" is the file type of a quarterly GSTR-1 or an IFF (#870). */
function unverifiedLabel(t: string): string {
  return t === "quarterly" ? "the quarterly file type" : t.toUpperCase();
}

/** The file being made or last made on this screen, and the build of the return it was made from. */
export type ExportJob = { id: string; madeFor: string } | null;

/**
 * Make the GSTR-1 file (R1-M8 S6; #933). The button is off, with the reason beside it, while the
 * server's gate says no; once pressed the file is made in the background and this box asks until it is done. Nothing
 * here says "ready to upload" unless the server says the file is. The page holds the job, so the step strip above can
 * show that a file was made and a tab switch does not lose it.
 */
export function ExportPanel({ businessId, instanceId, gate, fingerprint, job, onJob, guideHref, formLabel = "GSTR-1", before = [] }: { businessId: string; instanceId: string; gate: ReturnDetail["export"]; fingerprint: string; job: ExportJob; onJob: (job: ExportJob) => void; guideHref: string; formLabel?: string; before?: { label: string; go: () => void }[] }) {
  const start = useStartExport(businessId, instanceId);
  const status = useExportStatus(businessId, instanceId, job?.id ?? null);
  const s = status.data;
  const busy = start.isPending || s?.status === "preparing";
  return (
    <section className="dl" aria-labelledby="file">
      <h2 id="file">Your {formLabel} file</h2>
      {!gate.ready && (
        <div className="stack">
          {before.length > 0 && (
            <>
              <p>Before you can make the file:</p>
              <div className="row">
                {before.map((b) => (
                  <Button key={b.label} variant="secondary" onClick={b.go}>
                    {b.label}
                  </Button>
                ))}
              </div>
            </>
          )}
          {gate.reasons.filter((r) => !(before.length > 0 && r.code === "blocks")).map((r) =>
            r.code === "period_gate" && gate.period_gate ? (
              <Banner tone="error" key={r.code}>
                <p>{r.message}</p>
                <ul>
                  {gate.period_gate.reasons.map((code) => (
                    <li key={code}>{GATE_REASON_TEXT[code] ?? "Not ready yet."}</li>
                  ))}
                </ul>
                <Link to={`/b/${businessId}/file-period?kind=${gate.period_gate.kind}&start=${gate.period_gate.start}`}>Go to File from your own invoices</Link>
              </Banner>
            ) : (
              <Banner tone="error" key={r.code}>
                {r.message}
              </Banner>
            ),
          )}
          {gate.to_accept > 0 && before.length === 0 && <p>{gate.to_accept === 1 ? "1 warning still needs" : `${gate.to_accept} warnings still need`} you to accept {gate.to_accept === 1 ? "it" : "them"} as shown. Open the return, Fix the checks, and choose “Accept as shown”.</p>}
        </div>
      )}
      {gate.ready && !s && (
        <MembersOnly instead={<p>The checks are done. The business can make its file now.</p>}>
          <p>The checks are done. Make the file for the GST portal from this return as it is now. We prepare it; we don't file it for you.</p>
        </MembersOnly>
      )}
      {s?.status === "ready" && <FileResult file={s} title={`Your file (version ${s.version})`} />}
      {s?.status === "ready" && (
        <p>
          You upload it on the GST portal yourself and file it there. <Link to={guideHref}>Open the upload guide</Link>
        </p>
      )}
      <MembersOnly>
      <div className="row">
        <Button
          variant={s?.status === "ready" ? "secondary" : "primary"}
          busy={busy}
          disabled={!gate.ready}
          onClick={() => start.mutate(undefined, { onSuccess: (r) => onJob({ id: r.job_id, madeFor: fingerprint }) })}
        >
          {busy ? "Making your file…" : s?.status === "ready" ? "Make the file again" : `Make my ${formLabel} file`}
        </Button>
      </div>
      </MembersOnly>
      {start.isError && <Banner tone="error">{errorText(start.error)}</Banner>}
      {status.isError && <Banner tone="error">We couldn't check on your file. {errorText(status.error)}</Banner>}
      {s?.status === "failed" && <Banner tone="error">{FAILED[s.error_code ?? ""] ?? "We couldn't make the file. Try again, or contact support."}</Banner>}
      <PlanNotice businessId={businessId} />
    </section>
  );
}
