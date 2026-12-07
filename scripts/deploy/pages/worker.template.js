// Cloudflare Pages worker for the web app and the landing page (D-131). Static files only: it picks which file
// a path gets and adds the security headers. It never sees the API (the browser calls the Mumbai API directly,
// D-094) and holds no secret. scripts/deploy/build_pages.mjs writes _worker.js from this file, with CONFIG
// filled in and the CloudFront routing function (infra/modules/cdn/viewer_request.js) pasted in below it,
// so both web hosts route a path the same way. Test: node scripts/deploy/pages/worker.test.mjs

const CONFIG = __CONFIG__;

__ROUTING__

// The same Content-Security-Policy and headers as the CloudFront fallback (infra/modules/cdn, LLD-1 §11.5).
// form-action does not fall back to default-src, so the upload bucket is named there as well as in connect-src.
function securityHeaders() {
  const upload = CONFIG.uploadOrigin ? " " + CONFIG.uploadOrigin : "";
  return {
    "Content-Security-Policy":
      "default-src 'self'; img-src 'self' data: blob:; connect-src 'self' " + CONFIG.apiOrigin + upload +
      "; frame-ancestors 'none'; base-uri 'none'; form-action 'self'" + upload,
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
  };
}

function parseCookies(header) {
  const out = {};
  for (const part of (header || "").split(";")) {
    const i = part.indexOf("=");
    if (i > 0) out[part.slice(0, i).trim()] = { value: part.slice(i + 1).trim() };
  }
  return out;
}

// Pages serves a folder's index.html at the folder's path and redirects /x/index.html to /x/, so ask for the folder.
function assetPath(uri) {
  return uri.endsWith("/index.html") ? uri.slice(0, -"index.html".length) : uri;
}

// Hashed app files never change; the two pages and the landing stylesheet are revalidated on every load, so a
// new deploy shows at once and someone who just signed in gets the app at "/", not a cached landing page.
function cacheControl(uri) {
  if (uri.startsWith("/assets/")) return "public, max-age=31536000, immutable";
  if (uri.startsWith("/_landing/fonts/") || uri.startsWith("/_landing/shots/")) return "public, max-age=86400";
  return "no-cache";
}

export function makeWorker(config = CONFIG) {
  Object.assign(CONFIG, config);
  return {
    async fetch(request, env) {
      const url = new URL(request.url);
      // The *.pages.dev name is another site from api.<domain>, so sign-in cannot work there: send people to the app's name.
      if (CONFIG.canonicalHost && url.hostname !== CONFIG.canonicalHost) {
        return Response.redirect("https://" + CONFIG.canonicalHost + url.pathname + url.search, 301);
      }
      if (request.method !== "GET" && request.method !== "HEAD") {
        return new Response("Method not allowed", { status: 405, headers: { Allow: "GET, HEAD", ...securityHeaders() } });
      }
      const uri = handler({ request: { uri: url.pathname, cookies: parseCookies(request.headers.get("Cookie")) } }).uri;
      const upstream = await env.ASSETS.fetch(new Request(new URL(assetPath(uri), url.origin), { method: request.method, headers: request.headers }));
      const response = new Response(upstream.body, upstream);
      for (const [k, v] of Object.entries(securityHeaders())) response.headers.set(k, v);
      if (upstream.ok) response.headers.set("Cache-Control", cacheControl(uri));
      if (url.pathname === "/" || url.pathname === "/index.html") response.headers.set("Vary", "Cookie");
      return response;
    },
  };
}

export default makeWorker();
