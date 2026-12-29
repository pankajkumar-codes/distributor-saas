import { useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";

const AT_FIRST = 5; // pages drawn before "Show more pages"
const MOST_PIXELS = 12_000_000; // per page: phones refuse a bigger canvas

/**
 * The pages of a PDF, drawn as pictures by pdf.js (#950). Phones can't show a PDF inside a page by themselves, and the
 * site's security policy blocks frames. Only the pages are drawn: no script, form or link inside the file runs. The library
 * loads when the first PDF is opened, with its own files from this site (vite.config.ts, `pdfFiles`).
 */
export function PdfPages({ bytes, zoom, onFail }: { bytes: ArrayBuffer; zoom: number; onFail: () => void }) {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [upTo, setUpTo] = useState(AT_FIRST);
  const fail = useRef(onFail);
  useEffect(() => {
    let closed = false;
    let done = () => {};
    void (async () => {
      try {
        const pdf = await import("pdfjs-dist/legacy/build/pdf.mjs");
        if (closed) return;
        const files = `/pdf-${pdf.version}/`;
        pdf.GlobalWorkerOptions.workerSrc = `${files}pdf.worker.js`;
        // The library keeps what it is given, so it gets a copy. WebAssembly is off: the site's policy doesn't allow it.
        const task = pdf.getDocument({ data: bytes.slice(0), useWasm: false, wasmUrl: files, standardFontDataUrl: files, cMapUrl: files, enableXfa: false, stopAtErrors: false });
        done = () => void task.destroy();
        const opened = await task.promise;
        if (!closed) setDoc(opened);
      } catch {
        if (!closed) fail.current();
      }
    })();
    return () => {
      closed = true;
      done();
    };
  }, [bytes]);
  if (!doc) return <p className="hint" aria-busy="true">Opening the file…</p>;
  return (
    <>
      {Array.from({ length: Math.min(upTo, doc.numPages) }, (_, i) => (
        <Page key={i} doc={doc} n={i + 1} zoom={zoom} onFail={() => fail.current()} />
      ))}
      {doc.numPages > upTo && (
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => setUpTo(upTo + 10)}>
          Show more pages ({doc.numPages - upTo} left)
        </button>
      )}
    </>
  );
}

function Page({ doc, n, zoom, onFail }: { doc: PDFDocumentProxy; n: number; zoom: number; onFail: () => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const fail = useRef(onFail);
  useEffect(() => {
    let closed = false;
    let stop = () => {};
    void (async () => {
      try {
        const page = await doc.getPage(n);
        const at = canvas.current;
        if (closed || !at) return;
        const plain = page.getViewport({ scale: 1 });
        const width = (at.parentElement?.clientWidth || plain.width) * zoom;
        const sharp = Math.min(Math.max(window.devicePixelRatio || 1, 1.5), Math.sqrt(MOST_PIXELS / (width * width * (plain.height / plain.width))));
        const viewport = page.getViewport({ scale: (width / plain.width) * sharp });
        at.width = Math.floor(viewport.width);
        at.height = Math.floor(viewport.height);
        at.style.width = `${Math.floor(width)}px`;
        const drawing = page.render({ canvas: at, viewport });
        stop = () => drawing.cancel();
        await drawing.promise;
      } catch (e) {
        if (!closed && (e as Error)?.name !== "RenderingCancelledException") fail.current();
      }
    })();
    return () => {
      closed = true;
      stop();
    };
  }, [doc, n, zoom]);
  return (
    <div className="preview-page">
      <canvas ref={canvas} role="img" aria-label={`Page ${n} of ${doc.numPages}`} />
    </div>
  );
}
