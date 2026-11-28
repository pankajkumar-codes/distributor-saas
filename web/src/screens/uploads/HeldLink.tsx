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
      {ids.map((id, i) => (
        <RunHeld key={id} businessId={businessId} runId={id} label={ids.length > 1 ? ` in file ${i + 1}` : ""} canConfirm={canConfirm} />
      ))}
    </>
  );
}

function RunHeld({ businessId, runId, label, canConfirm }: { businessId: string; runId: string; label: string; canConfirm: boolean }) {
  const run = useRun(businessId, runId);
  const held = run.data && run.data.status === "staged" ? (run.data.counts.held ?? 0) : 0;
  return (
    <>
      {held > 0 && <Held businessId={businessId} runId={runId} label={label} held={held} />}
      {run.data && <AddToReturns businessId={businessId} run={run.data} canConfirm={canConfirm} />}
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
