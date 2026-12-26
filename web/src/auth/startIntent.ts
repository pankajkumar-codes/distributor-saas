/**
 * Where a new seller came from (#624, D-145). The landing page's "Get my free summary" links to
 * /signup?start=marketplace. The value rides in the URL through sign-up (/signup, then /onboarding/business), never
 * in browser storage (LLD-1 §11.3), and the first business setup then opens Upload your reports instead of Home.
 * `gst`, `invoices` and `both` (#816) open the same sign-up with that answer to "What do you need?" already picked.
 * Only known values are kept, so the query can't steer the app anywhere else.
 */
const KNOWN = new Set(["marketplace", "gst", "invoices", "both"]);

export type StartIntent = "marketplace" | "gst" | "invoices" | "both";

export function startFrom(search: string): StartIntent | null {
  const start = new URLSearchParams(search).get("start");
  return start && KNOWN.has(start) ? (start as StartIntent) : null;
}

/** `path`, with ?start=… carried over from `search` when it holds a known start. */
export function withStart(path: string, search: string): string {
  const start = startFrom(search);
  return start ? `${path}?start=${start}` : path;
}
