import { Link } from "react-router-dom";

import { AddToReturns } from "./AddToReturns";
import { useRun } from "./useHeldRows";
import type { Upload } from "./sections";

/**
 * Under a file on the Upload page: how many of its rows are held and a link to the screen where they are decided.
 * Shows nothing while loading, on a failed read, or when no row is held (the page itself says what it knows).
 * Below it, the step that adds the file's rows to the returns (#521), for those who may upload.
 */
export function HeldLink({ businessId, upload, canConfirm = false }: { businessId: string; upload: Upload; canConfirm?: boolean }) {
  const ids = upload.run_ids ?? (upload.run_id ? [upload.run_id] : []);
  if (upload.status !== "parsed" || ids.length === 0) return null;
  return (
    <>
      {ids.map((id) => (
        <RunHeld key={id} businessId={businessId} runId={id} named={ids.length > 1} canConfirm={canConfirm} />
      ))}
    </>
  );
}

/** What each report of a file with several is, by its reader (the server's profile id). */
const KINDS: Record<string, string> = { orders: "Sales", returns: "Returns", cashback: "Cash back", mtr_b2c: "B2C sales", mtr_b2b: "B2B sales" };
const kindOf = (reader: string) => KINDS[reader.replace(/^.*\//, "").replace(/@.*$/, "")];

function RunHeld({ businessId, runId, named, canConfirm }: { businessId: string; runId: string; named: boolean; canConfirm: boolean }) {
  const run = useRun(businessId, runId);
  const held = run.data && run.data.status === "staged" ? (run.data.counts.held ?? 0) : 0;
  const kind = named && run.data ? kindOf(run.data.reader) : undefined;
  return (
    <>
      {held > 0 && <Held businessId={businessId} runId={runId} label={kind ? ` in ${kind}` : ""} held={held} />}
      {run.data && <AddToReturns businessId={businessId} run={run.data} canConfirm={canConfirm} kind={kind} />}
    </>
  );
}

function Held({ businessId, runId, label, held }: { businessId: string; runId: string; label: string; held: number }) {
  return (
    <div className="issue held-link">
      <span className="ic" aria-hidden="true">
        !
      </span>
      <div className="tx">
        <b>
          {held} row{held === 1 ? "" : "s"} held{label}
        </b>
        <span>They stay out of the return until you decide.</span>
      </div>
      <Link className="btn btn-primary btn-sm" to={`/b/${businessId}/uploads/runs/${runId}/held`}>
        Review held rows{label}
      </Link>
    </div>
  );
}
