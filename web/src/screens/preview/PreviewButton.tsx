import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

import { errorText, type ApiError } from "../../api/errors";
import { Banner } from "../../kit/Banner";
import { Button } from "../../kit/Button";
import { Dialog } from "../../kit/Dialog";
import { useSupportView } from "../../kit/SupportView";
import { shownName } from "../uploads/useBundle";
import { PdfPages } from "./PdfPages";
import { RowsPreview } from "./RowsPreview";
import { askPreview, usePreview, type Source } from "./usePreview";

type Props = { businessId: string; source: Source; name: string; runIds?: string[]; className?: string; label?: string; inRow?: boolean };

const isSheet = (name: string) => /\.(csv|xlsx|xls|zip|txt)$/i.test(name);

/** "Preview invoice" beside a file (#950): opens the file itself in a pop-up. Not offered in the support view: a file is the customer's. `inRow` is a plain link, which keeps a table's row its height. */
export function PreviewButton({ businessId, source, name, runIds, className = "btn-sm", label, inRow = false }: Props) {
  const [open, setOpen] = useState(false);
  if (useSupportView()) return null;
  const words = label ?? (isSheet(name) ? "Preview file" : "Preview invoice");
  return (
    <>
      <Button type="button" variant={inRow ? "link" : "secondary"} className={inRow ? "look-in" : className} aria-label={`${words}: ${shownName(name)}`} onClick={() => setOpen(true)}>
        {words}
      </Button>
      {open && <PreviewDialog businessId={businessId} source={source} name={name} runIds={runIds} onClose={() => setOpen(false)} />}
    </>
  );
}

const ZOOMS = [1, 1.5, 2, 3];

function PreviewDialog({ businessId, source, name, runIds = [], onClose }: Props & { onClose: () => void }) {
  const file = usePreview(businessId, source);
  const [zoom, setZoom] = useState(0);
  const [failed, setFailed] = useState(false);
  const [opening, setOpening] = useState<string>();
  const kind = file.data?.info.kind;
  const bytes = file.data?.bytes;
  const drawn = Boolean(bytes) && !failed;
  // The link lasts a minute, so a fresh one is asked for at the press.
  const openFile = async () => {
    setOpening(undefined);
    try {
      const { url } = await askPreview(businessId, source);
      if (url) window.location.assign(url); // sent as a download, so this page stays
    } catch (e) {
      setOpening(errorText(e as ApiError));
    }
  };
  // On the page itself, not inside the list: a panel's own drawing effects would hold the pop-up within it.
  return createPortal(
    <Dialog
      title={shownName(name)}
      className="dlg-preview"
      onClose={onClose}
      footer={
        <>
          {drawn && (
            <span className="preview-zoom" role="group" aria-label="Size">
              <Button type="button" variant="secondary" className="btn-sm" disabled={zoom === 0} aria-label="Smaller" onClick={() => setZoom(zoom - 1)}>
                −
              </Button>
              <span className="num">{ZOOMS[zoom] * 100}%</span>
              <Button type="button" variant="secondary" className="btn-sm" disabled={zoom === ZOOMS.length - 1} aria-label="Bigger" onClick={() => setZoom(zoom + 1)}>
                +
              </Button>
            </span>
          )}
          {(kind === "pdf" || kind === "image" || kind === "other") && (
            <Button type="button" variant="secondary" className="btn-sm" onClick={() => void openFile()}>
              Download
            </Button>
          )}
          <Button type="button" className="btn-sm" onClick={onClose}>
            Close
          </Button>
        </>
      }
    >
      <div className="preview-body" tabIndex={0} role="region" aria-label="The file">
        {file.isPending && <p className="hint" aria-busy="true">Opening the file…</p>}
        {file.error && (
          <Banner tone="error">
            We couldn't open this file. {"code" in file.error ? errorText(file.error) : ""}{" "}
            <Button type="button" variant="link" onClick={() => void file.refetch()}>
              Try again
            </Button>
          </Banner>
        )}
        {opening && <Banner tone="error">{opening}</Banner>}
        {kind === "gone" && <p>This file is no longer kept, so it can't be shown. What Kartaa read from it is still here.</p>}
        {kind === "other" && <p>This kind of photo can't be shown here. Press Download to open it on your device.</p>}
        {failed && <p>This file can't be shown here. Press Download to open it on your device.</p>}
        {kind === "rows" && <RowsPreview businessId={businessId} runIds={runIds} />}
        {drawn && kind === "pdf" && <PdfPages bytes={bytes!} zoom={ZOOMS[zoom]} onFail={() => setFailed(true)} />}
        {drawn && kind === "image" && <Picture bytes={bytes!} name={name} zoom={ZOOMS[zoom]} onFail={() => setFailed(true)} />}
      </div>
    </Dialog>,
    document.body,
  );
}

function Picture({ bytes, name, zoom, onFail }: { bytes: ArrayBuffer; name: string; zoom: number; onFail: () => void }) {
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    // The type is ours, not the file's, so a file that is really a web page can never be opened as one.
    const url = URL.createObjectURL(new Blob([bytes], { type: /\.png$/i.test(name) ? "image/png" : "image/jpeg" }));
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [bytes, name]);
  return src ? <img className="preview-photo" src={src} alt={`The file ${name}`} style={{ width: `${zoom * 100}%` }} onError={onFail} /> : null;
}
