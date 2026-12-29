import { useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type FormEvent, type ReactNode } from "react";

import { errorText, type ApiError } from "../../api/errors";
import { formatDateTimeIst } from "../../format/dates";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Panel } from "../filing/ledger";
import { HeldLink } from "./HeldLink";
import { ToPurchases } from "./ToPurchases";
import { TryAgain } from "./TryAgain";
import { foldsAway, notNeeded, OWN_INVOICE_TYPES, ownInvoiceProblem, ownInvoiceSection, sectionChip, settled, statusText, type Upload } from "./sections";
import { sendFile, uploadsKey, useUploads } from "./useUpload";
import { FilePicker } from "../../kit/FilePicker";
import { MembersOnly } from "../../kit/SupportView";

const waits = (u: Upload) => Number(!settled(u) || (u.staged_run_ids?.length ?? 0) > 0);

type Props = { businessId: string; label: string; hint: string; canUpload: boolean; note?: ReactNode };

const SHOWN = 3; // the files still to add to the returns, then the newest; the rest fold away

/**
 * Your own sales invoices: an Excel sheet, PDF invoices, or both, several files at once. Each file goes
 * to the section its type belongs to (Excel and CSV to the sheet reader, PDF to the PDF reader). The
 * server still decides everything about a file and answers in words; this card only shows them.
 * A zip of PDFs is not offered until the server takes one.
 */
export function OwnInvoicesCard({ businessId, label, hint, canUpload, note }: Props) {
  const id = useId();
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const keys = useRef(new Map<File, { current: string }>()); // one idempotency key per chosen file
  const [files, setFiles] = useState<File[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const [failed, setFailed] = useState<{ name: string; message: string }[]>([]);
  const [sending, setSending] = useState(false);
  const sheets = useUploads(businessId, "own_invoices_excel");
  const pdfs = useUploads(businessId, "own_invoices_pdf");
  const uploads = [...(sheets.data ?? []), ...(pdfs.data ?? [])].sort((a, b) => waits(b) - waits(a) || b.created_at.localeCompare(a.created_at));
  const chip = sectionChip(uploads);
  const mine = uploads.filter((u) => !foldsAway(u));
  const aside = uploads.filter(foldsAway); // bills, a marketplace's own invoices, second copies: not sales to look at here (#946)

  const choose = (picked: FileList | null) => {
    const chosen = Array.from(picked ?? []);
    keys.current = new Map(chosen.map((f) => [f, keys.current.get(f) ?? { current: crypto.randomUUID() }]));
    setFiles(chosen);
    setFailed([]);
    setProblems(chosen.flatMap((f) => (ownInvoiceProblem(f) ? [`${f.name}: ${ownInvoiceProblem(f)}`] : [])));
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (files.length === 0) return setProblems(["Choose a file first."]);
    if (problems.length > 0) return;
    setSending(true);
    const left: File[] = [];
    const errors: { name: string; message: string }[] = [];
    for (const file of files) {
      try {
        await sendFile(businessId, ownInvoiceSection(file.name), file, keys.current.get(file) ?? { current: crypto.randomUUID() });
      } catch (err) {
        const e2 = err as ApiError;
        left.push(file);
        errors.push({ name: file.name, message: e2.message || errorText(e2) });
      }
    }
    setSending(false);
    void queryClient.invalidateQueries({ queryKey: uploadsKey(businessId) }); // the list picks up the new files; the form does not wait for it
    setFiles(left); // only the ones that did not get through stay chosen, so pressing Upload again retries just those
    setFailed(errors);
    if (left.length === 0 && input.current) input.current.value = "";
  };

  const line = (u: Upload) => (
    <li key={u.id}>
      <FileLine upload={u} />
      <HeldLink businessId={businessId} upload={u} canConfirm={canUpload} />
      <ToPurchases businessId={businessId} upload={u} canUpload={canUpload} />
      <TryAgain businessId={businessId} upload={u} canUpload={canUpload} />
    </li>
  );
  return (
    <Panel title={label} aside={chip ? <span className={`chip ${chip.tone}`}>{chip.label}</span> : undefined}>
      <p className="pad-x hint">{hint}</p>

      {mine.length > 0 && <ul className="list files">{mine.slice(0, SHOWN).map(line)}</ul>}
      {mine.length > SHOWN && (
        <details className="earlier">
          <summary>More files ({mine.length - SHOWN})</summary>
          <ul className="list files">{mine.slice(SHOWN).map(line)}</ul>
        </details>
      )}
      {aside.length > 0 && (
        <details className="earlier" open={mine.length === 0 && aside.length === 1}>
          <summary>Not counted as your sales ({aside.length})</summary>
          <p className="pad-x hint">Bills, a marketplace's own invoices and second copies. Nothing here is added to your returns.</p>
          <ul className="list files">{aside.map(line)}</ul>
        </details>
      )}
      {note}
      {(sheets.error || pdfs.error) && <Banner tone="error">{errorText((sheets.error ?? pdfs.error)!)}</Banner>}

      {canUpload ? (
        <form onSubmit={submit} noValidate className="drop">
          <div className="field">
            <label htmlFor={`${id}-file`}>{uploads.length > 0 ? "Add more files" : "Choose files"}</label>
            <FilePicker
              ref={input}
              button={uploads.length > 0 ? "Add more files" : "Choose files"}
              id={`${id}-file`}
              multiple
              accept={OWN_INVOICE_TYPES.join(",")}
              aria-invalid={problems.length > 0 ? true : undefined}
              aria-describedby={problems.length > 0 ? `${id}-problem` : undefined}
              onChange={(e) => choose(e.target.files)}
            />
            {problems.length > 0 && (
              <div id={`${id}-problem`} className="error">
                <p>Nothing was sent. Fix this and choose the files again:</p>
                {problems.map((p) => (
                  <p key={p}>{p}</p>
                ))}
              </div>
            )}
          </div>
          <Button type="submit" variant="secondary" className="btn-sm" busy={sending}>
            {sending ? "Sending…" : "Upload"}
          </Button>
          {failed.length > 0 && (
            <Banner tone="error">
              {failed.map((f) => (
                <p key={f.name}>
                  {f.name}: {f.message}
                </p>
              ))}
              Press Upload to send these again.
            </Banner>
          )}
        </form>
      ) : (
        <MembersOnly>
          <p className="pad hint">Only an owner or admin can upload files.</p>
        </MembersOnly>
      )}
    </Panel>
  );
}

function FileLine({ upload }: { upload: Upload }) {
  const rejected = upload.status === "rejected" && !notNeeded(upload); // a file not needed here is no failure (#905)
  return (
    <div className={rejected ? "kv bad" : "kv"}>
      <span>
        <span>{upload.file_name}</span> · {formatDateTimeIst(upload.created_at)}
      </span>
      <span role={rejected ? "alert" : undefined} aria-busy={!settled(upload) || undefined}>
        {statusText(upload)}
      </span>
    </div>
  );
}
