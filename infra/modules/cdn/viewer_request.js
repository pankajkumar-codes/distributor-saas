// CloudFront viewer-request function for the web files (CloudFront serves no API, D-094). Which file a path gets:
//
//   /                      the Kartaa landing page for a visitor, the app's index.html for someone signed in
//                          (the app sets the plain `kartaa_in=1` hint cookie while a session is live;
//                          web/src/auth/session.ts). The hint only picks a static page; no authorization
//                          depends on it, and the app checks the real session itself.
//   /styles.css, /site.js, /fonts/*, /shots/*  the landing page's own files, kept under _landing/ in the bucket
//   /signin, /signup, /b/...  any path whose last segment has no dot is an app route: index.html
//   anything else          the file of that name (hashed /assets/*, favicon.svg)
//
// Before any of that, a request for another host name than CANONICAL_HOST (the bare <domain>, the cloudfront.net
// name) is answered with a 301 to the same path and query on CANONICAL_HOST, www.<domain> (D-148, #745): sign-in and its cookies belong to
// one origin. Terraform fills CANONICAL_HOST in (infra/modules/cdn/main.tf); empty means no redirect.
//
// The function runs before the cache lookup, so the cache key is the rewritten path: the two pages never
// share a cache entry even though the cache policy ignores cookies. Test: node infra/modules/cdn/routing.test.mjs
var CANONICAL_HOST = '';

function queryString(qs) {
  var parts = [];
  for (var name in qs || {}) {
    var entry = qs[name];
    var values = entry.multiValue ? entry.multiValue : [entry];
    for (var i = 0; i < values.length; i++) {
      parts.push(values[i].value === '' ? name : name + '=' + values[i].value);
    }
  }
  return parts.length ? '?' + parts.join('&') : '';
}

function handler(event) {
  var request = event.request;
  var uri = request.uri;
  var host = request.headers && request.headers.host && request.headers.host.value;
  if (CANONICAL_HOST && host && host !== CANONICAL_HOST) {
    return {
      statusCode: 301,
      statusDescription: 'Moved Permanently',
      headers: { location: { value: 'https://' + CANONICAL_HOST + uri + queryString(request.querystring) } },
    };
  }
  if (uri === '/' || uri === '/index.html') {
    var hint = request.cookies && request.cookies['kartaa_in'];
    request.uri = hint && hint.value === '1' ? '/index.html' : '/_landing/index.html';
  } else if (uri === '/styles.css' || uri === '/site.js' || uri.indexOf('/fonts/') === 0 || uri.indexOf('/shots/') === 0) {
    request.uri = '/_landing' + uri;
  } else if (uri.split('/').pop().indexOf('.') === -1) {
    request.uri = '/index.html';
  }
  return request;
}
