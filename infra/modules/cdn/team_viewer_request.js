// CloudFront viewer-request function for the company's own area (D-187), a separate site from the customers' one
// (viewer_request.js). Which file a path gets:
//
//   /, /signin, /support, /b/...  any path whose last segment has no dot is a page of the app: index.html
//   anything else                 the file of that name (hashed /assets/*, robots.txt, favicon.svg)
//
// Only CANONICAL_HOST answers. Any other host name (the cloudfront.net one) gets a plain 404 rather than the redirect
// the customers' site gives, so that name does not say where this area is. Terraform fills CANONICAL_HOST in
// (infra/modules/cdn/main.tf); empty means every host. Test: node infra/modules/cdn/routing.test.mjs
var CANONICAL_HOST = '';

function handler(event) {
  var request = event.request;
  var host = request.headers && request.headers.host && request.headers.host.value;
  if (CANONICAL_HOST && host !== CANONICAL_HOST) return { statusCode: 404, statusDescription: 'Not Found' };
  if (request.uri.split('/').pop().indexOf('.') === -1) request.uri = '/index.html';
  return request;
}
