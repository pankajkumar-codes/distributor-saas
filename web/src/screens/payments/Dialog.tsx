import { useEffect, useId, useRef, type ReactNode } from "react";

/** A pop-up in the look of DeliveryDialog: Escape, the × and a click outside close it; focus returns to the opener. */
export function Dialog({ title, sub, onClose, children, footer }: { title: string; sub?: ReactNode; onClose: () => void; children: ReactNode; footer: ReactNode }) {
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
        className="dlg"
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-t`}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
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
