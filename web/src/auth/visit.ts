/**
 * One visit to a public page, for the team's visit counts (D-196). The server keeps only the date, the page, the
 * sending site's host name and phone or computer; no cookie is sent (`credentials: "omit"`) and nothing is stored in
 * the browser. text/plain keeps it a simple request with no CORS preflight; the answer is ignored and a failure is
 * silent. Not sent on the team site, which has no public pages to count.
 */
import { API_ORIGIN } from "../api/origin";
import { TEAM_SITE } from "../site";

export function sendVisit(page: "/signup" | "/signin", referrer: string = document.referrer) {
  if (TEAM_SITE || typeof fetch !== "function") return;
  let ref = "";
  try {
    const host = referrer ? new URL(referrer).hostname : "";
    ref = host && host !== window.location.hostname ? host : "";
  } catch {
    ref = "";
  }
  try {
    fetch(`${API_ORIGIN}/api/v1/auth/visit`, {
      method: "POST",
      credentials: "omit",
      keepalive: true,
      headers: { "content-type": "text/plain" },
      body: JSON.stringify({ page, referrer: ref }),
    }).catch(() => {});
  } catch {
    // statistics only: never in the way of the page
  }
}
