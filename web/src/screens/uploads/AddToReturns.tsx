import { useState } from "react";
import { Link } from "react-router-dom";

import { errorText } from "../../api/errors";
import { Button } from "../../kit/Button";
import { useSingleFlight } from "../../kit/singleFlight";
import { useReturns, type ReturnRow } from "../filing/returns";
import { bandPath, needsBand, useConfirmCheck, useConfirmRun, type ChangedChoice, type ConfirmCheck } from "./useConfirmRun";
import type { Run } from "./useHeldRows";
import { canViewReturns } from "../../auth/roles";
import { useSupportView } from "../../kit/SupportView";

const LEFT_OUT: Record<string, string> = {
  set_aside: "left out by you",
  already_imported: "already in an earlier file",
  duplicate: "repeated in this file",
  skipped_zero: "zero value",
};

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/**
 * Under a read file on the Upload page: the step that adds its rows to the returns (POST /runs/{id}/confirm).
 * The server decides whether the file can go in (GET confirm-check) and says why not in its own words; this
 * only shows that. Held rows must be decided first (leaving a row out, with a note, is one decision). Once
 * confirmed, the file shows as added, with a link to the GSTR-1 it went into.
 */
export function AddToReturns({ businessId, run, canConfirm, kind }: { businessId: string; run: Run; canConfirm: boolean; kind?: string }) {
  const staged = run.status === "staged";
  const check = useConfirmCheck(businessId, run.id, staged && canConfirm);
  const confirm = useConfirmRun(businessId, run.id);
  const once = useSingleFlight();
  const [choice, setChoice] = useState<ChangedChoice>("accept");

  if (run.status === "confirmed" || confirm.data) {
    return (
      <div className="issue ok add-to-returns" role="status">
        <span className="ic" aria-hidden="true">
          ✓
        </span>
        <div className="tx">
          <b>{kind && `${kind}: `}Added to your returns</b>
          <span>{confirm.data ? `${plural(confirm.data.documents, "document")} from this file ${confirm.data.documents === 1 ? "is" : "are"} in your returns.` : "This file's rows are in your returns."}</span>
        </div>
        <ReturnLinks businessId={businessId} months={run.months} />
      </div>
    );
  }
  if (!staged || !canConfirm || !check.data) {
    return check.error ? <p className="hint add-to-returns">{errorText(check.error)}</p> : null;
  }

  const c = check.data;
  // Nothing to add, so nothing is offered (#937): every row is zero, repeated or already in an earlier file.
  if (c.can_confirm && c.included === 0) {
    return (
      <p className="pad-x hint add-to-returns">
        {kind && `${kind}: `}No sales to add from this file.
        <LeftOut check={c} />
      </p>
    );
  }
  const undecided = c.blockers.find((b) => b.code === "rows_undecided");
  const others = c.blockers.filter((b) => b.code !== "rows_undecided");
  const add = () =>
    once((done) => confirm.mutate({ changed: c.changed, choice }, { onSettled: done }));

  return (
    <div className={c.can_confirm ? "issue ok add-to-returns" : "issue add-to-returns"}>
      <span className="ic" aria-hidden="true">
        {c.can_confirm ? "✓" : "!"}
      </span>
      <div className="tx">
        {c.can_confirm ? (
          <>
            <b>{kind && `${kind}: `}Ready to add to your returns</b>
            <span>
              {plural(c.included, "row")} {c.included === 1 ? "goes" : "go"} into GSTR-1.
              <LeftOut check={c} />
            </span>
          </>
        ) : (
          <>
            <b>{kind && `${kind}: `}{undecided ? `Decide ${plural(undecided.count, "held row")} first` : "This file can't go into your returns yet"}</b>
            <span>{undecided ? "Then add this file to your returns. To add only the other rows, leave a held row out with a note." : "Fix what's listed, then look again."}</span>
            {others.length > 0 && (
              <ul className="blockers">
                {others.map((b) => (
                  <li key={b.code}>
                    {b.label}
                    {b.rows.length > 0 && ` (row${b.rows.length === 1 ? "" : "s"} ${b.rows.join(", ")}${b.count > b.rows.length ? ", …" : ""})`}
                    {b.code === "hsn_too_short" && needsBand(c) && (
                      <>
                        {" "}
                        <Link to={bandPath(businessId)}>Set last year's turnover band</Link>
                      </>
                    )}
                    {b.code === "before_first_quarter" && (
                      <>
                        {" "}
                        <Link to={`/b/${businessId}/settings#filing`}>Start from an earlier quarter</Link>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        {c.can_confirm && c.changed > 0 && (
          <fieldset className="plain changed-choice">
            <legend>{plural(c.changed, "row")} changed since an earlier file</legend>
            <label>
              <input type="radio" name={`changed-${run.id}`} checked={choice === "accept"} onChange={() => setChoice("accept")} /> Use the new values
            </label>
            <label>
              <input type="radio" name={`changed-${run.id}`} checked={choice === "skip"} onChange={() => setChoice("skip")} /> Keep the earlier ones
            </label>
          </fieldset>
        )}
        {/* The turnover band matters only when it is what stops the file (#937): long enough codes pass either way. */}
        {c.notes.filter((n) => n.code !== "hsn_band_missing" || needsBand(c)).map((n) => (
          <span key={n.code} className="note">
            {n.label}
          </span>
        ))}
        {confirm.error && (
          <span className="error" role="alert">
            {confirm.error.message || errorText(confirm.error)}
          </span>
        )}
      </div>
      {c.can_confirm && (
        <Button type="button" variant="primary" className="btn-sm" busy={confirm.isPending} onClick={add}>
          Add to my returns
        </Button>
      )}
    </div>
  );
}

function LeftOut({ check }: { check: ConfirmCheck }) {
  const parts = Object.entries(check.left_out)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => `${n} ${LEFT_OUT[k] ?? k.replace(/_/g, " ")}`);
  return parts.length > 0 ? <> Not added: {parts.join(", ")}.</> : null;
}

/** "2026-10" → the financial year it falls in, "2026-27". */
export function fyOf(month: string): string {
  const [y, m] = month.split("-").map(Number);
  const start = m >= 4 ? y : y - 1;
  return `${start}-${String((start + 1) % 100).padStart(2, "0")}`;
}

/** Links to the GSTR-1 return(s) covering the file's months; Filing home when none is found (or the list fails). */
export function ReturnLinks({ businessId, months }: { businessId: string; months: string[] }) {
  const fys = [...new Set(months.map(fyOf))];
  const fy = fys.length === 1 ? fys[0] : undefined;
  const support = useSupportView();
  const mayOpen = !support || canViewReturns(support); // support sees the returns only when they were shared too
  const returns = useReturns(businessId, fy, fys.length === 1 && mayOpen);
  if (!mayOpen) return null;
  const found: ReturnRow[] = [];
  for (const m of months) {
    const day = `${m}-01`;
    const r = returns.data?.returns.find((x) => x.form === "GSTR1" && x.period_start <= day && day <= x.period_end);
    if (r && !found.some((f) => f.instance_id === r.instance_id)) found.push(r);
  }
  if (found.length === 0) {
    return (
      <Link className="btn btn-secondary btn-sm" to={`/b/${businessId}/filing`}>
        Open GST filing
      </Link>
    );
  }
  return (
    <span className="row-links">
      {found.map((r) => (
        <Link key={r.instance_id} className="btn btn-secondary btn-sm" to={`/b/${businessId}/filing/${r.instance_id}`}>
          Open GSTR-1 for {r.period_label}
        </Link>
      ))}
    </span>
  );
}
