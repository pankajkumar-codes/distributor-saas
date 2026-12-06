/**
 * The Kartaa mark (Pankaj, 2026-12-07, #594): a circle in the brand colour holding a K whose lower leg is a tick.
 * Kar = tax (the K), taa = the one who files it (the tick). Replaces the rounded-square K with a dot (too close to
 * Kimi's icon). The same drawing is web/public/favicon.svg, landing/favicon.svg and the Android launcher icon.
 */
export function KartaaMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true" focusable="false" className="kartaa-mark">
      <circle cx="24" cy="24" r="24" fill="var(--accent)" />
      <g fill="none" stroke="var(--accent-ink)" strokeWidth="4.4" strokeLinecap="round" strokeLinejoin="round">
        <path d="M14.5 12v24" />
        <path d="M15.5 25 28 13" />
        <path d="M18 26.5 24.5 34.5 34.5 22" />
      </g>
    </svg>
  );
}
