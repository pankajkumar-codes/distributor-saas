import { useQueries } from "@tanstack/react-query";
import { useId, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

import { errorText } from "../../api/errors";
import { formatDate, formatDateTimeIst, todayIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { EmptyState } from "../../kit/EmptyState";
import { SearchBox } from "../../kit/PageHead";
import { Pager } from "../../kit/Pager";
import { useUrlPage, useUrlSearch } from "../../kit/lists";
import { Panel } from "../filing/ledger";
import { PreviewButton } from "../preview/PreviewButton";
import { HeldLink } from "./HeldLink";
import { OnAi } from "./ReadWithAi";
import { fileChip, groupOf, leftOut, settled, statusText, type Group, type Upload } from "./sections";
import { ToPurchases } from "./ToPurchases";
import { TryAgain } from "./TryAgain";
import { shownName } from "./useBundle";
import { confirmCheckQuery } from "./useConfirmRun";
import { useMarkNonGst } from "./useUpload";

type Show = "all" | Exclude<Group, "other">;
const SHOWS: { key: Show; label: string; none: string }[] = [
  { key: "all", label: "All", none: "No files yet. Add one above." },
  { key: "todo", label: "Needs you", none: "Nothing needs you here." },
  { key: "returns", label: "In your returns", none: "No file from here is in your returns yet." },
  { key: "out", label: "Left out", none: "No file was left out." },
];

const SEARCH_FROM = 10; // with fewer files than this, a search box is only in the way

/**
 * Every file of one page (#949), newest first: sent on its own or in a zip, used or left out. A file left out keeps its
 * reason, and a duplicate names the earlier file. Which list is open, its page and the search live in the URL.
 * `compact` is for your own invoices, where a month can have a hundred or more: one line each, opened for the rest.
 */
export function FileList({ businessId, uploads, canUpload, compact = false }: { businessId: string; uploads: Upload[]; canUpload: boolean; compact?: boolean }) {
  const [params, setParams] = useSearchParams();
  const { page, setPage, per, setPer } = useUrlPage(params, setParams);
  const at = SHOWS.find((s) => s.key === params.get("show")) ?? SHOWS[0];
  const inShow = (s: Show) => (s === "all" ? uploads : uploads.filter((u) => groupOf(u, uploads) === s));
  const { search, setSearch, q } = useUrlSearch(params, setParams);
  const searchId = useId();
  const words = q.toLowerCase();
  const found = inShow(at.key).filter((u) => `${u.file_name} ${u.from_zip?.file_name ?? ""}`.toLowerCase().includes(words));
  const shown = found.slice(page * per, (page + 1) * per);
  const open = (key: Show) =>
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev);
        if (key === "all") out.delete("show");
        else out.set("show", key);
        out.delete("page");
        return out;
      },
      { replace: true },
    );
  return (
    <Panel title="Your files" className="ufiles">
      <div className="filters" role="group" aria-label="Show">
        {SHOWS.map((s) => (
          <button key={s.key} type="button" aria-pressed={s.key === at.key} onClick={() => open(s.key)}>
            {s.label} <span className="num">{inShow(s.key).length}</span>
          </button>
        ))}
      </div>
      {(uploads.length > SEARCH_FROM || q !== "") && (
        <div className="ufile-search">
          <SearchBox id={searchId} label="Search by file name" value={search} onChange={setSearch} />
        </div>
      )}
      {found.length === 0 && <EmptyState title={q ? `No file here has "${q}" in its name.` : at.none} />}
      {compact && found.length > 0 && (
        <div className="ufile-cols" aria-hidden="true">
          <span>File</span>
          <span>Added</span>
          <span>Where it stands</span>
          <span>Why</span>
        </div>
      )}
      <ul aria-label={`Files: ${at.label}`}>
        {shown.map((u) => (compact ? <FileLine key={u.id} businessId={businessId} upload={u} canUpload={canUpload} /> : <FileRow key={u.id} businessId={businessId} upload={u} canUpload={canUpload} />))}
      </ul>
      {(found.length > per || page > 0) && <Pager page={page} size={per} onSize={setPer} shown={shown.length} total={found.length} noun="files" onPage={setPage} />}
    </Panel>
  );
}

type RowProps = { businessId: string; upload: Upload; canUpload: boolean };

function FileRow({ businessId, upload: u, canUpload }: RowProps) {
  const chip = fileChip(u);
  return (
    <li className="ufile">
      <div className="ufile-h">
        <div>
          <b>{shownName(u.file_name)}</b>
          <Added upload={u} />
        </div>
        <span className={`chip ${chip.tone}`}>{chip.label}</span>
      </div>
      <FileBody businessId={businessId} upload={u} canUpload={canUpload} />
    </li>
  );
}

/** One file on one line (#949). Its reason is cut to the line; opening it shows the whole of it and what can be done. */
function FileLine({ businessId, upload: u, canUpload }: RowProps) {
  const [open, setOpen] = useState(false);
  const chip = fileChip(u);
  return (
    <li className="ufile-li">
      <Look businessId={businessId} upload={u} className="btn-sm on-line" />
      <details className="ufile-line" onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>
          <b>{shownName(u.file_name)}</b>
          <span className="when">{formatDate(todayIst(new Date(u.created_at)))}</span>
          <span>
            <span className={`chip ${chip.tone}`}>{chip.label}</span>
          </span>
          <span className="cut">
            <LineWhy businessId={businessId} upload={u} />
          </span>
        </summary>
        {/* Only an open line asks the server about its file: a page can have a hundred of them. */}
        {open && (
          <div className="ufile">
            <Added upload={u} />
            <FileBody businessId={businessId} upload={u} canUpload={canUpload} />
          </div>
        )}
      </details>
    </li>
  );
}

/** Why a file stands where it does, in one line. What a waiting file needs comes from the checks What to do next already made. */
function LineWhy({ businessId, upload: u }: { businessId: string; upload: Upload }): ReactNode {
  const waiting = u.repeat_of ? [] : (u.staged_run_ids ?? []);
  const checks = useQueries({ queries: waiting.map((id) => ({ ...confirmCheckQuery(businessId, id), enabled: false })) });
  if (u.ai) return u.ai.message;
  if (u.warnings?.length) return u.warnings.join(" ");
  if (waiting.length > 0) {
    const stopped = checks.find((c) => c.data && !c.data.can_confirm)?.data;
    if (stopped) return stopped.blockers[0]?.label;
    if (checks.some((c) => c.data?.changed)) return "Some rows changed since an earlier file.";
    return checks.every((c) => c.data) ? (checks.some((c) => c.data!.included > 0) ? "Ready to add." : "No sales to add from this file.") : null;
  }
  return leftOut(u) || !(u.status === "parsed") || u.note ? statusText(u) : null;
}

/** Opens the file itself: the invoice (for a zip holding one bill, that bill, #956), or the rows read from a sheet (#950). */
function Look({ businessId, upload: u, className }: { businessId: string; upload: Upload; className?: string }) {
  if (u.status === "pending") return null;
  return <PreviewButton businessId={businessId} source={{ of: "upload", id: u.id }} name={u.inside ?? u.file_name} runIds={u.run_ids} className={className} />;
}

function Added({ upload: u }: { upload: Upload }) {
  return (
    <span className="sub2">
      {formatDateTimeIst(u.created_at)}
      {u.from_zip && <> · from {shownName(u.from_zip.file_name)}</>}
      {u.inside && <> · holds {shownName(u.inside)}</>}
    </span>
  );
}

function FileBody({ businessId, upload: u, canUpload }: RowProps) {
  const failed = u.status === "rejected" && !leftOut(u) && (!u.ai || u.ai.state === "not_read");
  return (
    <>
      {/* A read file's own lines under this say where it stands, so its row doesn't say it twice. */}
      {!(u.status === "parsed" && !u.repeat_of && !u.ai && (u.run_ids?.length ?? 0) > 0 && !u.note) && (
        <p className={failed ? "why bad" : "why"} aria-busy={!settled(u) || undefined}>
          {statusText(u)}
        </p>
      )}
      {u.warnings?.map((w) => (
        <p className="why warn-line" key={w}>
          {w}
        </p>
      ))}
      {!u.repeat_of && <HeldLink businessId={businessId} upload={u} canConfirm={canUpload} />}
      <OnAi businessId={businessId} upload={u} canUpload={canUpload} />
      <ToPurchases businessId={businessId} upload={u} canUpload={canUpload} />
      <TryAgain businessId={businessId} upload={u} canUpload={canUpload} />
      {canUpload && u.can_mark_non_gst && <NonGst businessId={businessId} upload={u} />}
      <div className="row-actions look">
        <Look businessId={businessId} upload={u} />
      </div>
    </>
  );
}

/** For a file nothing could read: the seller knows whether it is a GST invoice (#949). It was left out already. */
function NonGst({ businessId, upload }: { businessId: string; upload: Upload }) {
  const mark = useMarkNonGst(businessId, upload.id);
  return (
    <div className="row-actions">
      <Button type="button" variant="secondary" className="btn-sm" busy={mark.isPending} onClick={() => mark.mutate()}>
        It's a non-GST invoice, leave it out
      </Button>
      {mark.error && <Banner tone="error">{errorText(mark.error)}</Banner>}
    </div>
  );
}
