import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { api, call } from "../../api/client";
import { errorText, type ApiError } from "../../api/errors";
import type { components } from "../../api/schema";
import { Banner } from "../../kit/Banner";
import { Loading } from "../../kit/Loading";
import { Pager } from "../../kit/Pager";
import { CELLS, shownCell } from "../uploads/rowCells";

const ROWS = 25;
const STATUS: Record<string, string> = { new: "Read", already_imported: "Already in an earlier file", changed: "Changed since an earlier file", duplicate: "Repeated in this file", conflict: "Differs within this file", invalid: "Can't be read", held: "Waits for your decision", skipped_zero: "Zero value" };

/** What Kartaa read from a sheet or a zip, a page of rows at a time (#950): there is no picture of a sheet to show. */
export function RowsPreview({ businessId, runIds }: { businessId: string; runIds: string[] }) {
  const [at, setAt] = useState(0);
  const [page, setPage] = useState(0);
  const runId = runIds[at];
  const rows = useQuery<components["schemas"]["RowsOut"], ApiError>({
    queryKey: ["b", businessId, "runs", runId, "preview-rows", page],
    queryFn: () => call(() => api.GET("/api/v1/b/{business_id}/runs/{run_id}/rows", { params: { path: { business_id: businessId, run_id: runId }, query: { limit: ROWS, offset: page * ROWS } } })),
    enabled: Boolean(runId),
  });
  if (!runId) return <p className="hint">Kartaa has read no rows from this file, so there is nothing to show here. You can open the file itself.</p>;
  if (rows.error) return <Banner tone="error">{errorText(rows.error)}</Banner>;
  if (!rows.data) return <Loading rows={4} />;
  const list = rows.data.rows;
  const cells = CELLS.filter(([k]) => list.some((r) => r.shown?.[k]));
  return (
    <>
      <p className="hint">These are the rows Kartaa read from the file{list[0] ? `, from ${list[0].file_name}` : ""}.</p>
      {runIds.length > 1 && (
        <div className="row-actions" role="group" aria-label="Reports in this file">
          {runIds.map((id, i) => (
            <button key={id} type="button" className="btn btn-secondary btn-sm" aria-pressed={i === at} onClick={() => { setAt(i); setPage(0); }}>
              Report {i + 1}
            </button>
          ))}
        </div>
      )}
      <div className="preview-rows" tabIndex={0} role="region" aria-label="Rows of the file">
        <table className="ltable">
          <thead>
            <tr>
              <th scope="col">Row</th>
              {cells.map(([k, label]) => (
                <th scope="col" key={k}>{label}</th>
              ))}
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {list.map((r) => (
              <tr key={r.row_id}>
                <td className="num">{r.row_number}</td>
                {cells.map(([k]) => (
                  <td key={k} className="num">{r.shown?.[k] ? shownCell(k, r.shown[k]) : ""}</td>
                ))}
                <td>{STATUS[r.status] ?? r.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {(rows.data.has_more || page > 0) && <Pager page={page} size={ROWS} shown={list.length} hasMore={rows.data.has_more} noun="rows" onPage={setPage} />}
    </>
  );
}
