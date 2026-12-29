import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from "react";

const REACHABLE = "a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled)";

/** Tab goes round inside the pop-up: from the last control to the first, and back with Shift. */
function keepInside(e: KeyboardEvent<HTMLDivElement>) {
  const all = [...e.currentTarget.querySelectorAll<HTMLElement>(REACHABLE)];
  const edge = e.shiftKey ? all[0] : all.at(-1);
  if (document.activeElement !== edge) return;
  e.preventDefault();
  (e.shiftKey ? all.at(-1) : all[0])?.focus();
}

/** A pop-up in the look of DeliveryDialog: Escape, the × and a click outside close it; Tab stays inside, and focus returns to the opener. */
export function Dialog({ title, sub, onClose, children, footer, className = "" }: { title: string; sub?: ReactNode; className?: string; onClose: () => void; children: ReactNode; footer: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const id = useId();
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    box.current?.querySelector<HTMLElement>("input, textarea, select, button:not(.xbtn)")?.focus();
    return () => opener?.focus?.();
  }, []);
  return (
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={box}
        className={`dlg ${className}`.trim()}
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-t`}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
          if (e.key === "Tab") keepInside(e);
        }}
      >
        <div className="between">
          <h2 id={`${id}-t`}>{title}</h2>
          <button type="button" className="xbtn" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        {sub && <p className="hint">{sub}</p>}
        {children}
        <div className="row dlg-actions">{footer}</div>
      </div>
    </div>
  );
}
