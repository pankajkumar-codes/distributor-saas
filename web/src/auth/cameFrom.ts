/**
 * Where a new customer came from, sent once with the sign-up (for the team's Acquisition dashboard). Like ?start=
 * (startIntent.ts) it rides in the URL through both sign-up steps and is never put in browser storage (LLD-1 §11.3).
 *
 * - utm_source, utm_medium, utm_campaign: the campaign tags of the link the person followed.
 * - ref: the site that sent them, which the landing page passes on (landing/site.js) because once they click Sign up
 *   there, the browser's referrer is our own page. Without it, the browser's referrer is used if it is another site.
 *
 * The server cuts every value down to a short tag and drops what doesn't fit (service/came_from.py), so this only
 * carries values; it never fails a sign-up.
 */
import { startFrom } from "./startIntent";

export const CAME_FROM_KEYS = ["utm_source", "utm_medium", "utm_campaign", "ref"] as const;
const MAX = 200;

export type CameFrom = {
  source?: string;
  medium?: string;
  campaign?: string;
  referrer?: string;
  start?: string;
};

function hostOf(url: string): string | undefined {
  try {
    return new URL(url).hostname || undefined;
  } catch {
    return undefined;
  }
}

/** What to send with the sign-up, from the page's query, the browser's referrer and our own host name. */
export function cameFrom(search: string, referrer: string, ownHost: string): CameFrom {
  const q = new URLSearchParams(search);
  const get = (key: string) => q.get(key)?.slice(0, MAX) || undefined;
  const browserRef = referrer ? hostOf(referrer) : undefined;
  const out: CameFrom = {
    source: get("utm_source"),
    medium: get("utm_medium"),
    campaign: get("utm_campaign"),
    referrer: get("ref") ?? (browserRef && browserRef !== ownHost ? browserRef : undefined),
    start: startFrom(search) ?? undefined,
  };
  return Object.fromEntries(Object.entries(out).filter(([, v]) => v !== undefined)) as CameFrom;
}

/** `path` with the campaign tags and ref from `search` kept, added to whatever query `path` already has. */
export function keepCameFrom(path: string, search: string): string {
  const from = new URLSearchParams(search);
  const [base, query = ""] = path.split("?");
  const to = new URLSearchParams(query);
  for (const key of CAME_FROM_KEYS) {
    const value = from.get(key);
    if (value) to.set(key, value.slice(0, MAX));
  }
  const s = to.toString();
  return s ? `${base}?${s}` : base;
}
