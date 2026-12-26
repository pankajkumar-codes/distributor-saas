# Security and Privacy Requirements

## Threat model priorities
- Cross-tenant data exposure.
- Broken object-level authorization.
- Unauthorized invoice, stock, payment, or tax-record mutation.
- Duplicate effects caused by retries or concurrent requests.
- Malicious or malformed uploaded spreadsheets.
- Exposed credentials, tokens, exports, or uploaded files.
- Unsafe PDF/file access.
- Sensitive information leaking through logs, errors, or analytics.
- Compromised dependencies or deployment secrets.

## Required controls
- Server-side authorization for every tenant-owned object.
- Tenant-aware repository/query patterns and, where suitable, database-level defense in depth.
- Secure password/session management or a reviewed identity provider.
- Rate limiting and abuse controls appropriate to exposed endpoints.
- CSRF protections where applicable; secure cookie flags; strict CORS policy.
- Input validation and output encoding.
- Safe file type/size limits, parsing limits, and formula-injection protections for spreadsheet exports.
- Private object storage with authorization checks and expiring links where appropriate.
- Secrets outside source control; separate credentials per environment.
- Dependency scanning and patch process.
- Structured logs that omit secrets and unnecessary personal/financial data.
- Audit logs for sensitive operations.
- Application and API access logs kept for one year in Mumbai (D-155, #697): CERT-In asks for 180 days and the DPDP Rules 2025 for one year.
- A written incident procedure (`docs/RUNBOOK.md`, "Incidents", #710): record, contain, keep evidence, work out the reach, report and tell the affected businesses, with the 6-hour and 72-hour periods found in the legal check. A lawyer has not confirmed those periods yet.
- Encryption in transit and managed encryption at rest where available.
- Backup protection, access control, retention, and restoration testing.
- Least-privilege production roles and restricted operational access.

## Testing requirements
- Attempt cross-tenant reads/writes using guessed IDs.
- Test tenant scope on search, exports, downloads, reports, and background tasks.
- Test concurrent invoice/stock operations.
- Test malformed, oversized, duplicate, and formula-containing import files.
- Verify logs do not include credentials or full sensitive payloads.
- Verify a backup can be restored to a clean environment.

## Release 1 threat-model delta (HLD DOC-4 §10, approved 2026-10-24)
These sharpen the priorities above for the approved design (docs/ARCHITECTURE.md). Each row names its test, and a feature that touches a row isn't done until that test passes.

**Trust boundaries:**
1. Browser ↔ CloudFront/API Gateway: everything from the client is untrusted, including business IDs, object IDs, roles shown in the UI and money values. The server recomputes all of them.
2. Unauthenticated routes (auth and public share links): rate-limited, with uniform replies.
3. API ↔ database: the tenant is set from the verified membership only.
4. Worker: jobs carry IDs, not data. The worker re-opens a unit of work with the job's business ID and its recorded actor, so RLS applies to jobs too.
5. Mailer: outside the VPC, with no database access; SES only.
6. Support staff: access only through grants.
7. Company accounts (D-187): a separate site, separate accounts and a role checked by the database on every call ("The company's own area" below).

**Authorization:** every route declares a permission (`require(permission)`), and a CI route-coverage check fails any route that has neither a permission nor an isolation-matrix entry. Role refusals return 404.

| Threat | Mitigation | Test |
|---|---|---|
| Cross-tenant ID guessing (API, exports, jobs, presigned keys) | Membership check + RLS + S3 keys under the business prefix, issued only by the API | Isolation suite per route and per job type, run as `app_rw` |
| Account enumeration via sign-up, verify or reset | Uniform reply and timing class on all three; an existing account gets an email, not an error | Byte-identical response and status on all three routes |
| Code brute force | 5 tries, 10 minutes, per-email and per-IP limits | Sign-up and sign-in code tests |
| Password rules, sign-up and reset | One refdata policy checked on the server in four places and aligned with the Cognito pool; a weak password is refused before any code is sent or try counted (the check is a pure function of the text, so it costs no database write); `GET /auth/password-policy` is public and cached for 60 s; the password is never logged, audited, stored in a code row or mailed | Password policy, alignment and never-logged tests |
| Password guessing at sign-in | 10 tries per email per 15 minutes; only wrong guesses count (a right password gives its try back, D-060), the per-IP limit counts every request | Sign-in limit tests |
| Second sign-in while a session is live | One active session per user: the sign-in opens nothing until the person says yes on the new browser; the other session then ends (D-092). A token that was never confirmed has no session row, so no route accepts it; a "no" is stored as an ended session so it cannot be turned into a yes | One-session tests A session counts as live only if used in the last 30 minutes (D-093); older ones are ended when the new sign-in opens. |
| Stolen access token after sign-out | 5-minute tokens + per-request session check | Session tests |
| Sign-out the server never confirmed (offline, 2 s without an answer, a 5xx) | The tab is signed out at once and does not refresh with the old cookie until the next sign-in; the sign-in page says "We could not end your session on our server. If this computer is shared, close the browser."; the request is repeated once in the background after 5 s (cookie only), and the page then says the session has ended, or keeps the notice. The server session otherwise ends when it expires. Residual: on a shared computer the old refresh cookie can stay until then (D-073) | Session and sign-in tests |
| CSRF on refresh | `SameSite=Strict`, path-scoped cookie, Origin check | Refresh from another origin is refused |
| Share-link guessing or replay | 128-bit token, hashed at rest, expiry, revoke, IP throttle, uniform 404 | Share-link tests |
| Formula injection in exports and uploads | Neutralise on every export and on parse | Export and import suites |
| Malicious upload (zip bomb, huge XLSX) | Size limit in the presigned POST policy, row and column limits in the parser, worker memory and timeout caps | Oversize and bomb fixtures |
| Oversized text or request body (#738, #739) | Every string, list and map in a request body or query has a maxLength/maxItems in the API schema; any body over 1 MB is refused with 413 before it is parsed (`platform_common/bodylimit.py`). The web app checks a picked file's type and size before sending it, reads a signature or logo picture's pixel size from its header before drawing it (at most 10 MB and 50 megapixels), and every text box carries the server's maxLength (`web/src/kit/limits.ts`) | `app/tests/test_input_limits.py` walks the OpenAPI schema and fails on any field without a limit; `libs/platform_common/tests/test_bodylimit.py`; `web/tests/unit/limits.test.tsx` |
| Codes, tokens or passwords in logs | Log filter on `password`, `code` and `token` fields; no request bodies in access logs; mail queue rules | Log-capture test for codes, tokens and the test password |
| Request values in database error logs (GSTINs, names, amounts) | `hide_parameters=True` on every engine, and `platform_common/logsafe.py` replaces any database error in a log record with its type, SQLSTATE, table, constraint and SQL placeholders, never PostgreSQL's message or DETAIL (#501) | `libs/platform_common/tests/test_logsafe.py` on SQLite and PostgreSQL |
| Support abuse | Grants only, read only, only the sections the owner ticked (D-195: `platform_common/support_access.py` lists each readable route and its section; a route not listed is refused, and no route hands out a file), audited per request, refused looks included | Grant tests, `app/tests/test_support_sections_postgres.py` |
| Tampering with filed figures | Insert-only snapshots, checksums, audit link | UPDATE/DELETE as `app_rw` fails |
| Privilege escalation inside a tenant at the database (e.g. self-promotion, self-invite as owner) | RLS write policies by role, owner-row trigger, column-level grants on invitations (identity migrations 0004 and 0005) | PostgreSQL RLS write tests in `app/src/app/modules/identity/tests` |

**Secrets and encryption:**
- KMS on S3 and RDS.
- Secrets Manager and IAM database auth.
- Verification codes and share tokens are stored only as hashes.
- Nothing secret is kept in the repo.

## Rate limits (D-120, #472)

Three layers, outermost first:

1. **API Gateway stage throttle** (`infra/modules/api`): 50 requests a second, burst 100, for the whole API, and 10 a
   second, burst 20, for `/api/v1/auth/*`. Shared by every caller, so it protects the servers, not one user from
   another. Not exercised until the first AWS deploy; the local demo has no API Gateway.
2. **Lambda reserved concurrency** (`infra/modules/function`, `reserved_concurrency`): caps how many copies run, and
   so the bill. To be set once the account's concurrency limit is raised (P-4).
3. **App limits** (`platform.rate_counters`, numbers in refdata so they change without a release, 429 with
   Retry-After):
   - before sign-in, per email and per IP address: sign-up and reset codes, code checks, sign-in, two-step codes,
     token refresh (`auth.*`);
   - per user: GSTIN lookup; per business: team invites (20 a day); support TOTP recovery (`support.*`);
   - per user per business, every write route and the heavy reads (`app/ratelimits.py`, `ratelimit.*`): PDFs 120 an
     hour, exports 30, upload steps 120, return rebuilds 60, issuing or cancelling documents 300, invoice-form
     estimates 3000, any other change 1200. `app/tests/test_ratelimits.py` fails when a write route is in neither
     `LIMITS` nor `NO_LIMIT` (with a reason).

Counting is per user and per business on purpose: a count per business alone would let a stranger who calls another
business's routes (and gets 404) use up that business's allowance. Plain page reads have no app counter (each counter
is a database write); the gateway throttle covers them. No AWS WAF yet: WAF cannot attach to an HTTP API, so it would
need a REST API or CloudFront in front (D-094); revisit before go-live or on signs of abuse.

## Data residency (D-094)
Tenant data, files, backups and logs that hold them stay in AWS Mumbai (ap-south-1) and Hyderabad (ap-south-2). No replication, backup copy, multi-region key or global inference profile; no third-party service receives tenant data unless it processes it in India and the decision is recorded. The CI check `scripts/ci_checks/india_only.py` fails the build on any other region name or cross-region construct; the only exception is the CloudFront certificate in `us-east-1`. CloudFront serves only public static files; the API is a regional API Gateway endpoint in Mumbai (D-096), and sets its own security headers. Real tenant data never goes to GitHub, CI, AI sessions or shared project files.

## Data handling
Use synthetic data in development and tests. Do not upload production customer records to external AI tools unless the data-handling implications have been explicitly reviewed and approved.

## Dependencies (#502)

- Every Python dependency of the app, platform_common and the migrator is pinned to one exact version;
  `scripts/ci_checks/python_pins.py` (lint job) fails a range or two versions of one package. The renderer has its own
  hashed lock (`scripts/renderer_lock.py`); the web app's pins are checked by `web/scripts/check-pins.mjs`.
- CI fails on any known vulnerability: `scripts/ci_checks/pip_audit.py` runs `pip-audit --strict` on the app's runtime
  set and on the renderer lock (lint job), retrying when no report comes back, and skips only advisories listed in
  `scripts/ci_checks/pip_audit_ignore.yaml` with a reason and an expiry at most 90 days ahead (an expired entry fails
  the job, #509). `npm audit --omit=dev --audit-level=high` runs in the web job. Gitleaks scans the whole history
  (secrets job).
- No source maps in the production web build: `web/scripts/check-no-sourcemaps.mjs` runs after every `npm run build`
  (including the deploy workflow's) and in the CI web job (#516).
- Local PostgreSQL (`docker-compose.yml`) listens on 127.0.0.1 only (#516).
- Dependabot (`.github/dependabot.yml`) proposes upgrades weekly for pip and npm and monthly for GitHub Actions; each
  goes through CI and review like any PR. Transitive Python dependencies are resolved at install time and are covered
  by the audit, not by a lock.

## Two-step sign-in (D-123, #503)

Optional and off by default (TD-4a), required only for company accounts (support staff and the rest of the team, D-187). Home asks owners and CAs to turn it on; "Not
now" hides the prompt for 30 days on every device (`identity.users.totp_nudge_dismissed_at`,
`POST /api/v1/me/totp-nudge/dismiss`). Each dismissal is a user-level audit row, `auth.totp_nudge_dismissed` (#509).

## The company's own area (D-187, #813)

A company account (`identity.users.staff_role`: owner, support, marketing or product) and a customer are never the same
account. What holds that up:

- **Two sites, two cookies.** The API accepts sign-in, sign-up, refresh and reset from two origins (`identity/sites.py`).
  A company account signs in only from `TEAM_ORIGIN`, with its own refresh cookie; a customer only from `APP_ORIGIN`.
  The wrong site answers exactly as a wrong password does.
- **Emails follow the account (#830).** A company account gets the team version of every email about its login, with links
  to `TEAM_ORIGIN` (`service/account_mail.py`). The version is chosen from the account, not from the site that was asked,
  so a customer who asks for a reset on the team site still gets the customer email. No customer email names the team site
  (tested over every template).
- **Who can join.** Only an email the owner added (`identity.staff_invites`, 7 days). Adding an email any customer login
  uses is refused, and it is checked again when the code is entered. The setup page answers the same for every email.
  A business can't invite a company email; its answer does not say why. Triggers refuse a role for someone who is a
  member of a business, and a membership for someone with a role.
- **What each role opens.** `identity.auth_staff_may(area)` decides, inside the database, from the signed-in user:
  support (owner, support), numbers (owner, marketing, product), emails (owner, marketing), team (owner). It needs
  two-step sign-in on. The routes and the definer functions both ask it, so a route that forgot would still get no rows.
  Anyone else gets 404.
- **Customer data.** No role sees any business's records except support, read-only under a grant the owner gave. The
  numbers and email lists come from definer functions that return ids, dates, kinds and emails, nothing from inside a
  business. Opening an email list, and every change to the team, is an audit row; the list's addresses are not.
- **Removing someone** deletes their login and sessions at once. The owner can't remove or change themselves, so there
  is always an owner.
- **Hidden, not secret.** The customers' build names nothing of this site (`web/scripts/check-team-separate.mjs` fails
  the build otherwise), and every answer says `noindex`. The name itself can still be found: certificates are listed in
  public logs. What protects the area is the sign-in, not the name.

## Compressed API answers (production-ready item 7)

The API gzips answers over 1 KB (`CompressAnswers` in `app/src/app/api.py`), because API Gateway HTTP APIs don't.
Answers that carry a secret are never compressed: everything under `/api/v1/auth/` (tokens) and `/api/v1/me/totp/`
(the two-step secret). A compressed secret beside text the caller chose is what the BREACH attack measures. A new
route that returns a token or secret must go under one of those paths or be added to `_NEVER_COMPRESS`.
