import { useEffect, useId, useReducer, useRef, useState, type FormEvent } from "react";

import { Link } from "react-router-dom";

import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { ErrorDetail } from "../../kit/ErrorDetail";
import { GIVE_UP_MS, pollingGaveUp, sendBundle, shownName, useBundle, useChooseFile, useStageBundle, type Bundle, type BundleFile } from "./useBundle";
import { PreviewButton } from "../preview/PreviewButton";
import { AiNote } from "./ReadWithAi";
import { ToPurchases } from "./ToPurchases";
import { uploadsPath } from "./sections";
import { useUploads } from "./useUpload";
import { FilePicker } from "../../kit/FilePicker";
import { Loading } from "../../kit/Loading";
import { FILE_MAX, fileProblem } from "../../kit/limits";

type Props = { businessId: string; bundleId: string | null; onBundle: (id: string | null) => void };

const SECTION_WORDS: Record<NonNullable<BundleFile["section"]>, string> = {
  amazon: "Amazon",
  flipkart: "Flipkart",
  meesho: "Meesho",
  own_invoices_excel: "Your invoices (Excel)",
  own_invoices_pdf: "Your invoices (PDF)",
};
const PAGE_WORDS = { ...SECTION_WORDS, own_invoices_excel: "Your own invoices", own_invoices_pdf: "Your own invoices" };
const PDF_NOTE = "Will be read as your invoices. Any we can't read clearly are held for you to look at.";

function sizeWords(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * One zip of mixed reports. The server sorts the files by what is inside them; the seller sees the list
 * before anything is read, can move a file to another report or leave it out, then asks for the files to be
 * read. Reading goes through the ordinary uploads, so every file, also one left out, is listed on its own page (#949). Which zip the
 * card follows lives in the URL (`?bundle=<id>`), so a reload picks up where it was.
 */
export function BundleCard({ businessId, bundleId, onBundle }: Props) {
  const id = useId();
  const [staging, setStaging] = useState(false);
  const bundle = useBundle(businessId, bundleId, staging);
  const data = bundle.data;

  return (
    <section className={`panel bundle${bundleId ? "" : " one-line"}`} aria-labelledby={`${id}-h`}>
      <div className="panel-h">
        <h2 id={`${id}-h`}>A zip of your reports</h2>
        <span className="hint">One zip with several reports: we sort them by what is inside, and read them only after you check the list.</span>
      </div>
      {!bundleId && <StartForm businessId={businessId} onBundle={onBundle} />}
      {!bundleId && <AiNote businessId={businessId} />}
      {bundleId && bundle.isPending && <Loading rows={2} />}
      {bundleId && bundle.error && (
        <Banner tone="error">
          We couldn't load this zip. {errorText(bundle.error)}
          <ErrorDetail error={bundle.error} />{" "}
          <Button type="button" variant="link" onClick={() => bundle.refetch()}>
            Try again
          </Button>{" "}
          <Button type="button" variant="link" onClick={() => onBundle(null)}>
            Start again
          </Button>
        </Banner>
      )}
      {data && (
        <div className="pad">
        <BundleView
          businessId={businessId}
          bundle={data}
          staging={staging}
          onStaging={setStaging}
          onAgain={() => {
            setStaging(false);
            onBundle(null);
          }}
        />
        </div>
      )}
    </section>
  );
}

function StartForm({ businessId, onBundle }: { businessId: string; onBundle: (id: string) => void }) {
  const id = useId();
  const key = useRef(crypto.randomUUID());
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState<string>();
  const [error, setError] = useState<ApiError>();
  const [sending, setSending] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(undefined);
    if (!file) return setProblem("Choose a zip file first.");
    if (problem) return;
    setSending(true);
    try {
      onBundle(await sendBundle(businessId, file, key));
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setSending(false);
    }
  };

  return (
    <form onSubmit={submit} noValidate className="drop">
      <div className="field">
        <label htmlFor={`${id}-file`}>Choose a zip file</label>
        <FilePicker
          button="Choose a zip file"
          id={`${id}-file`}
          accept=".zip"
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? `${id}-problem` : undefined}
          onChange={(e) => {
            const picked = e.target.files?.[0] ?? null;
            key.current = crypto.randomUUID();
            setFile(picked);
            setError(undefined);
            setProblem(picked ? fileProblem(picked, { maxBytes: FILE_MAX.zip, endings: [".zip"], typeWords: "a zip file" }) : undefined);
          }}
        />
        {problem && (
          <p id={`${id}-problem`} className="error">
            {problem}
          </p>
        )}
      </div>
      {error && (
        <Banner tone="error">
          {errorText(error)}
          <ErrorDetail error={error} />
        </Banner>
      )}
      <Button type="submit" variant="secondary" className="btn-sm" busy={sending}>
        {sending ? "Sending…" : "Send the zip"}
      </Button>
    </form>
  );
}

function BundleView({
  businessId,
  bundle,
  staging,
  onStaging,
  onAgain,
}: {
  businessId: string;
  bundle: Bundle;
  staging: boolean;
  onStaging: (on: boolean) => void;
  onAgain: () => void;
}) {
  const choose = useChooseFile(businessId, bundle.id);
  const stage = useStageBundle(businessId, bundle.id);
  const [moved, setMoved] = useState<{ n: number; message: string }>();

  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const stopped = pollingGaveUp(bundle, staging);
  const watching = !stopped && (bundle.status === "pending" || bundle.status === "received" || bundle.status === "staging" || (staging && bundle.status === "classified"));
  // Polling stops at the limit without anything changing on the screen, so draw once more when it is reached.
  useEffect(() => {
    if (!watching) return;
    const left = Date.parse(bundle.created_at) + GIVE_UP_MS - Date.now();
    const t = setTimeout(redraw, Math.max(0, left) + 50);
    return () => clearTimeout(t);
  }, [watching, bundle.created_at]);

  if (bundle.status === "pending" || bundle.status === "received") {
    return (
      <p aria-busy="true" role="status">
        {stopped ? "This is taking longer than usual. It is still going on our side. Reload this page in a few minutes to check." : "Sorting your files. Many PDFs can take a minute or two. You can leave this page; it keeps going."}
      </p>
    );
  }
  if (bundle.status === "rejected" || bundle.status === "expired") {
    return (
      <>
        <Banner tone="error">{bundle.status === "expired" ? "This zip has expired. Send it again." : bundle.reject_message || "We couldn't use this zip."}</Banner>
        <Button type="button" onClick={onAgain}>
          Send another zip
        </Button>
      </>
    );
  }

  const readable = bundle.files.filter((f) => f.state === "used");
  const bills = bundle.files.filter(isBill);
  const working = bundle.status === "staging" || (staging && bundle.status === "classified");

  if (bundle.status === "staged") {
    return (
      <>
        <p role="status">
          Sent for reading: {readable.length} {readable.length === 1 ? "file" : "files"} from {shownName(bundle.file_name)}. Each file is listed on the page it belongs to.
        </p>
        <FileList bundle={bundle} businessId={businessId} locked choose={undefined} />
        <Button type="button" onClick={onAgain}>
          Send another zip
        </Button>
      </>
    );
  }

  return (
    <>
      <p>
        <strong>{shownName(bundle.file_name)}</strong> · {sizeWords(bundle.size_bytes)}. Check the list, then ask us to read the files.
      </p>
      <FileList
        bundle={bundle}
        businessId={businessId}
        locked={working}
        choose={(n, section) => {
          setMoved(undefined);
          choose.mutate(
            { n, section },
            { onError: (e) => setMoved({ n, message: e.message || errorText(e) }) },
          );
        }}
        problem={moved}
      />
      {stage.error && (
        <Banner tone="error">
          {errorText(stage.error)}
          <ErrorDetail error={stage.error} />
        </Banner>
      )}
      {working && stopped && (
        <p role="status" className="hint">
          This is taking longer than usual. It is still going on our side. Reload this page in a few minutes to check.
        </p>
      )}
      {bills.length > 0 && <p className="hint">{bills.length === 1 ? "1 file is a bill" : `${bills.length} files are bills`} to your business. After this step, each one gets an Add to Purchases button here.</p>}
      {readable.length === 0 && bills.length === 0 && <p className="hint">None of these files can be read. Move one to a report, or send another zip.</p>}
      <Button
        type="button"
        busy={working || stage.isPending}
        disabled={readable.length === 0 && bills.length === 0}
        onClick={() => {
          onStaging(true);
          stage.mutate(undefined, { onError: () => onStaging(false) });
        }}
      >
        {working || stage.isPending ? "Sending them to be read…" : readable.length === 0 && bills.length > 0 ? "Keep the bills for Purchases" : `Read ${readable.length} ${readable.length === 1 ? "file" : "files"}`}
      </Button>{" "}
      <Button type="button" variant="link" onClick={onAgain} disabled={working}>
        Send a different zip
      </Button>
    </>
  );
}

/** A bill to the business: not a sale, kept so it can go to Purchases (#946). */
const isBill = (f: BundleFile) => f.state === "not_used" && (f.reason_code === "bill_to_you" || f.reason_code === "bill_marketplace_fee");
/** What will be read first, then the bills, then the rest; the zip's own order within each. */
const place = (f: BundleFile) => (f.state === "used" ? 0 : isBill(f) ? 1 : 2);

function FileList({
  bundle,
  businessId,
  locked,
  choose,
  problem,
}: {
  bundle: Bundle;
  businessId: string;
  locked: boolean;
  choose: ((n: number, section: BundleFile["section"]) => void) | undefined;
  problem?: { n: number; message: string };
}) {
  return (
    <table className="products">
      <thead>
        <tr>
          <th scope="col">File</th>
          <th scope="col">What it is</th>
          <th scope="col">What happens</th>
        </tr>
      </thead>
      <tbody>
        {[...bundle.files].sort((a, b) => place(a) - place(b) || a.n - b.n).map((f) => (
          <tr key={f.n}>
            <td data-label="File">
              {shownName(f.file_name)}
              <br />
              <span className="hint">{sizeWords(f.size_bytes)}</span>
            </td>
            <td data-label="What it is">
              {choose && !locked && f.state !== "not_selected" ? (
                <select
                  aria-label={`What ${shownName(f.file_name)} is`}
                  value={f.state === "dropped" ? "" : (f.section ?? "")}
                  onChange={(e) => choose(f.n, (e.target.value || null) as BundleFile["section"])}
                >
                  <option value="">{isBill(f) ? "A purchase bill" : "Don't use this file"}</option>
                  {bundle.selectable_sections.map((s) => (
                    <option key={s} value={s}>
                      {SECTION_WORDS[s]}
                    </option>
                  ))}
                </select>
              ) : (
                (f.section && SECTION_WORDS[f.section]) || (isBill(f) ? "A purchase bill" : "—")
              )}
              {problem?.n === f.n && (
                <p className="error" role="alert">
                  {problem.message}
                </p>
              )}
            </td>
            <td data-label="What happens">
              <FileOutcome file={f} />
              {locked && f.listed_in && (
                <>
                  {" "}
                  <Link to={uploadsPath(businessId, f.listed_in)}>See it under {PAGE_WORDS[f.listed_in]}</Link>
                </>
              )}
              {locked && f.upload_id && <PreviewButton businessId={businessId} source={{ of: "upload", id: f.upload_id }} name={f.file_name} />}
              {isBill(f) && f.upload_id && <BillOf businessId={businessId} uploadId={f.upload_id} file={f} />}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A bill's own line in the uploads says whether it is in Purchase invoices already (#956), so it is never offered twice. */
function BillOf({ businessId, uploadId, file }: { businessId: string; uploadId: string; file: BundleFile }) {
  const list = useUploads(businessId, file.listed_in ?? null, Boolean(file.listed_in));
  if (file.listed_in && list.isPending) return null;
  const mine = list.data?.find((u) => u.id === uploadId);
  return <ToPurchases businessId={businessId} upload={mine ?? { id: uploadId, file_name: file.file_name, reject_reason: file.reason_code, can_add_to_purchases: true }} canUpload />;
}

function FileOutcome({ file }: { file: BundleFile }) {
  if (file.state === "used") {
    const note = file.note ?? (file.section === "own_invoices_pdf" ? PDF_NOTE : null);
    return (
      <>
        Will be read.
        {note && (
          <>
            <br />
            <span className="hint">{note}</span>
          </>
        )}
      </>
    );
  }
  if (isBill(file)) return <>{file.reason}</>;
  if (file.state === "dropped") return <>Left out. You chose not to use it.</>;
  return <>Not used. {file.reason ?? ""}</>;
}
