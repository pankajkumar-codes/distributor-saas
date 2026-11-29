# Production runbook

How Kartaa is deployed and operated for the invited test launch (D-131). One production environment, `prod`; no
staging (2026-11-02). Nothing here has run against real AWS or Cloudflare yet: the first deploy waits for
Pankaj's accounts and his approval. What was rehearsed, and how, is at the end.

## What runs where

| Piece | Where | Holds tenant data? |
| --- | --- | --- |
| Web app and landing page (static files) | Cloudflare Pages, project `PAGES_PROJECT`, on `https://<domain>` | No. Static files only; the browser calls the API directly |
| API, worker, mailer, renderer, migrator, retention | AWS Lambda, Mumbai (`ap-south-1`) | Yes |
| Database | RDS PostgreSQL, Mumbai, private subnets, 35 days of automated backups | Yes |
| Uploads, PDFs, exports | S3, Mumbai, KMS-encrypted, versioned | Yes |
| Sign-in | Cognito, Mumbai | Yes (emails) |
| API name `api.<domain>` | API Gateway regional endpoint, Mumbai. DNS record at Cloudflare **DNS only (grey cloud)** | Yes |

Data stays in India (D-094). The one rule to never break by hand: the `api` DNS record must stay **DNS only**.
Switching it to "Proxied" (orange cloud) would send API traffic, with tenant data, through Cloudflare's network.

The app and API share one registrable domain (`<domain>` and `api.<domain>`), so the SameSite=Strict sign-in
cookie works (D-096). The `*.pages.dev` name redirects to `<domain>`.

## First deploy (once)

Steps marked **Pankaj** need his accounts. Do them in order.

1. **Pankaj: domain.** Buy it at Cloudflare Registrar, so DNS is already on Cloudflare.
2. **Pankaj: AWS setup, one command.** On a machine with the AWS CLI signed in as `pankaj-admin` (Mumbai) and
   Terraform 1.10.x:
   ```sh
   terraform -chdir=infra/bootstrap init
   terraform -chdir=infra/bootstrap apply
   ```
   It creates the Terraform state bucket, GitHub as a sign-in provider, and the role `distsaas-github-deploy`,
   which only this repository's `prod` environment can use (no stored AWS keys). Note the two outputs,
   `state_bucket` and `deploy_role_arn`. Cost: a few cents a month for the bucket.
3. **Pankaj: Lambda quota.** Service Quotas > AWS Lambda > Concurrent executions: request 156 (free; AWS answers
   in a few days). Until it is approved, set `RESERVE_CONCURRENCY` to `false` below.
4. **Pankaj: API certificate.** AWS console, region Mumbai > Certificate Manager > Request > public certificate
   for `api.<domain>`, DNS validation. Copy the CNAME it shows into Cloudflare DNS as **DNS only**. Wait for
   "Issued" (minutes) and note the certificate ARN.
5. **Pankaj: Cloudflare token.** Cloudflare dashboard > My Profile > API Tokens > Create Token > Custom: one
   permission, Account > Cloudflare Pages > Edit, for your account only. Note the token and your account ID
   (dashboard home, right side).
6. **Pankaj: GitHub environment.** Repository Settings > Environments > New environment `prod`:
   - Required reviewers: yourself. Deployment branches: `main` only. **Do not skip these two:** the AWS deploy
     role trusts any job that runs in the `prod` environment, so these settings are what keep it to reviewed runs
     from `main`.
   - Environment variables: `AWS_DEPLOY_ROLE_ARN`, `TF_STATE_BUCKET` (step 2), `WEB_ORIGINS`
     (`["https://<domain>"]`), `API_DOMAIN` (`api.<domain>`), `API_CERT_ARN` (step 4), `BUDGET_ALERT_EMAILS`
     (`["you@…"]`), `CLOUDFLARE_ACCOUNT_ID`, `PAGES_PROJECT` (for example `kartaa`), and `RESERVE_CONCURRENCY`
     = `false` while the quota request is pending.
   - Environment secret: `CLOUDFLARE_API_TOKEN` (step 5).
7. **Pankaj approves the first production deploy** (it creates paid AWS resources, about USD 49 a month).
8. **Run it:** Actions > deploy > Run workflow > target `prod`. Approve `plan`, read the plan in the run summary,
   approve `apply`, approve `web`. On this first run the web job's smoke check fails, because DNS does not point
   anywhere yet. That is expected; do step 9 and re-run the failed job.
9. **DNS, once:**
   - `api` CNAME to the `api_regional_domain_name` output of the apply (in the apply job's log), **DNS only**.
   - Cloudflare > Workers & Pages > the project > Custom domains > add `<domain>`. Cloudflare adds the record.
10. **Confirm the emails** AWS sends: the alarm topic subscription and the budget.
11. **Smoke check by hand** (see below), then re-run the web job so its automatic check passes.

Email (invites, sign-in codes, password reset) needs SES on the domain: verify it in SES (Mumbai) with the DKIM
records in Cloudflare DNS, request production access, then set `MAIL_DOMAIN` and deploy again. Until then the
SES sandbox only delivers to verified addresses.

## Routine deploy

Merge to `main`, then Actions > deploy > Run workflow (`prod`). Approve the three jobs. The migrator runs inside
the apply, before the API and worker change; a migration error fails the apply and changes nothing else. The web
job deploys only after the apply succeeded.

## Smoke check

The workflow checks `https://api.<domain>/api/v1/health` and that `https://<domain>/signin` carries the
Content-Security-Policy naming the API. By hand, after the first deploy and after any risky change:

1. `https://<domain>/` shows the landing page in a private window; Sign up opens the app.
2. Sign up, sign in, wait 6 minutes (the access token lasts 5) and click around: the session refreshes.
3. Sign out, and sign in again.
4. Create a practice invoice and download its PDF (the renderer works).
5. Upload a small own-invoices file and add it to the returns.
6. Invite a second address (needs SES out of the sandbox, or a verified address).

## Rollback

- **Web files:** Cloudflare > the Pages project > Deployments > an earlier production deployment > Rollback.
  Instant, and touches nothing in AWS.
- **Backend:** revert the change on `main` (`git revert`, a normal PR), then deploy. Migrations only go forward:
  a revert never undoes one, which is why every migration is additive (destructive ones need an approval
  header, CI checks it). If a migration itself damaged data, restore (below).

## Backups and restore

- RDS keeps automated backups for 35 days (TD-22) with point-in-time restore to any second in that window.
  Deletion protection is on, and deleting the instance keeps a final snapshot.
- Uploaded files and PDFs are versioned in S3: an overwritten or deleted file can be recovered from its earlier
  version for the retention set per area in `infra/modules/storage`.
- **Restore a database:** RDS console > the instance > Actions > Restore to point in time > a new instance name,
  same subnet group and security group. Check the data, then decide with the CEO: point the app at it (change the
  Terraform `database` module's identifier through a reviewed PR) or copy the missing rows back. Never restore
  over the live instance.
- **Restore drill:** not run yet. Do one in the first week after launch: restore to `distsaas-prod-drill`, confirm
  it reaches "Available" and holds yesterday's rows (connect from a Lambda in the VPC or the RDS query editor),
  then delete it the same hour (it bills hourly). Record the date and the time it took here.

## Monitoring and alarms

Alarms email `BUDGET_ALERT_EMAILS` through the SNS topic `distsaas-prod-alarms`:

| Alarm | Meaning | First look |
| --- | --- | --- |
| `*-jobs-dlq`, `*-mail-dlq`, `*-render-dlq` | A job, email or PDF failed five times | The worker, mailer or renderer log |
| `*-api-errors`, `*-worker-errors`, `*-renderer-errors` | A function crashed (not a handled 4xx/5xx) | That function's log |
| `*-api-5xx` | More than 5 server errors in 5 minutes, twice running | API log; the database |
| `*-db-cpu` | Database above 80% CPU for 15 minutes | RDS console > Monitoring; a heavy report or a loop |
| `*-retention-errors` | A retention run failed | The retention log names the rule |
| Budget | Spend forecast above 80% or actual above 100% of USD 60 | Billing > Cost Explorer by service |

Logs: CloudWatch > Log groups > `/aws/lambda/distsaas-prod-<function>`.

## Incidents

Owner for the test launch: Pankaj. Support contact: still to be chosen (on the landing page once set).

1. **Acknowledge** the alarm or report; note the time.
2. **Stop the harm:** roll back the web files or revert the backend change. If data is exposed or tampered with,
   make the app unreachable first (Cloudflare > the project > Custom domains > remove `<domain>`, and in API
   Gateway set the stage's throttle to 0) and keep every log.
3. **Tell the invited businesses** by email what happened and what they should do.
4. **Report:** Indian rules may require reporting a cyber incident or a personal-data breach within hours
   (CERT-In directions, the DPDP Act). Confirm the obligations with a lawyer before launch; this runbook does not
   decide them.
5. **Write it up** within a week: what happened, why, and the fix. File a GitHub issue for each follow-up.

## Secrets

- No long-lived AWS keys exist: GitHub signs in through OIDC for an hour per job.
- The database master password and the app's HMAC keys are generated by Terraform and kept in Parameter Store
  (SecureString). The app reads them at start-up. Nothing is in GitHub.
- `CLOUDFLARE_API_TOKEN` is an environment secret that can only edit Pages. Rotate it yearly or at once if leaked
  (Cloudflare > API Tokens > Roll), then update the secret.

## Costs

- AWS: about USD 49 a month for prod (the private network endpoints are the largest line), before GST; budget
  alert at USD 60. Estimates, not a bill.
- Cloudflare Pages: free plan. Every page and file request passes the site's worker, and the free plan allows
  100,000 worker requests a day, plenty for a test launch. Above that, requests fail until the next day unless the
  account moves to the paid Workers plan.

## Limits of this setup

- The emulator rehearsal (D-130) cannot run our Lambda code or a real PostgreSQL, and Cloudflare cannot be
  emulated, so the first real deploy is also the first test of: the india-only Deny on VPC functions (check each
  function is created with it; if AWS refuses, stop and fix the policy, never switch the guard off), Cognito's
  real token claims, SES, and the CORS answer on an expired-token 401 from API Gateway.
- The deploy role has AdministratorAccess (with the India-only deny). A least-privilege policy is a follow-up (#574).
- One availability zone for the database and the private endpoints; Multi-AZ is a later decision (TD-22).

## What was rehearsed (2026-11-29)

- `terraform test` in `infra/envs/prod` (also in CI): the production root planned with mocked AWS for Cloudflare
  Pages (no CloudFront), the CloudFront fallback, deploying without reserved concurrency, and a refused unknown web
  host.
- The Pages worker on Cloudflare's own runtime (`wrangler pages dev` with the built app and landing page): landing
  page for a visitor, app for a signed-in browser and for every app route, landing stylesheet, hashed scripts with
  a year's caching, a 404 (not the app) for a missing script, 405 for a POST, and the full set of security headers.
  The app's sign-in page rendered in Chromium under that CSP with no violations.
- `node scripts/deploy/pages/worker.test.mjs` (also in CI) for the same rules with a fake asset server.
