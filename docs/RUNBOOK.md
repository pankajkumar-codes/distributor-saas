# Production runbook

How Kartaa is deployed and operated for the invited test launch (D-131, D-148). One production environment, `prod`;
no staging (2026-11-02). Everything is on AWS; the domain `kartaa.co.in` is registered at Spaceship, which only
points its name servers at Route 53. Nothing here has run against real AWS yet: the first deploy waits for Pankaj's
approval. What was rehearsed, and how, is at the end.

## What runs where

| Piece | Where | Holds tenant data? |
| --- | --- | --- |
| Landing page and web app (static files), `https://kartaa.co.in` | S3 (Mumbai, private) behind CloudFront. `www.kartaa.co.in` and the cloudfront.net name redirect to `kartaa.co.in` | No. Static files only; the browser calls the API directly |
| API, `https://api.kartaa.co.in` | API Gateway regional endpoint, Mumbai, not behind CloudFront (D-096) | Yes |
| API, worker, mailer, renderer, migrator, retention | AWS Lambda, Mumbai (`ap-south-1`) | Yes |
| Database | RDS PostgreSQL, Mumbai, private subnets, automated backups for `DB_BACKUP_DAYS` days (35 by default; 1 while on the AWS Free plan) | Yes |
| Uploads, PDFs, exports | S3, Mumbai, KMS-encrypted, versioned | Yes |
| Sign-in | Cognito, Mumbai | Yes (emails) |
| Email sending (`no-reply@kartaa.co.in`) | SES, Mumbai; DKIM, SPF (`mail.kartaa.co.in`) and DMARC records in Route 53 | Yes (the email) |
| DNS | Route 53 hosted zone `kartaa.co.in` (made by `infra/bootstrap`; records by `infra/modules/domain`) | No |
| Certificates | ACM: `api.kartaa.co.in` in Mumbai; `kartaa.co.in` + `www` in us-east-1, because CloudFront only accepts certificates from there | No (public names and keys only) |

Data stays in India (D-094). CloudFront's edges serve only the public static files; the API's DNS record is an
alias straight to the Mumbai endpoint, so API traffic never passes CloudFront.

The site and the API share one registrable domain (`kartaa.co.in` and `api.kartaa.co.in`), so the SameSite=Strict
sign-in cookie works (D-096). One host serves both the landing page and the app (`/` picks the page,
`infra/modules/cdn/viewer_request.js`), so there is no separate `app.` name.

## First deploy (once)

Steps marked **Pankaj** need his accounts. Do them in order.

1. **Pankaj: AWS setup, one command.** On a machine with the AWS CLI signed in as `pankaj-admin` (Mumbai) and
   Terraform 1.17.x:
   ```sh
   aws login --region ap-south-1            # sign in as pankaj-admin in the browser
   eval "$(aws configure export-credentials --format env)"   # Terraform cannot read `aws login` itself
   terraform -chdir=infra/bootstrap init
   terraform -chdir=infra/bootstrap apply
   ```
   The exported credentials last about an hour; run the `eval` line again if Terraform says "No valid credential
   sources found".
   It creates the Terraform state bucket, GitHub as a sign-in provider, the role `distsaas-github-deploy`, which
   only this repository's `prod` environment can use (no stored AWS keys), and the Route 53 hosted zone for
   `kartaa.co.in`. Note the outputs `state_bucket`, `deploy_role_arn` and the four `name_servers`. Cost: about
   USD 0.50 a month for the zone, a few cents for the bucket.

   **Already ran it before #574 merged?** Run the same two commands once more after pulling `main`. Terraform
   shows it will create `distsaas-function-boundary` and `distsaas-github-deploy` (the deploy role's narrowed rights),
   attach the second to the role, and detach `AdministratorAccess`. Type `yes`. Nothing else changes and the outputs
   stay the same.
2. **Pankaj: name servers at Spaceship.** Spaceship > Domains > `kartaa.co.in` > Nameservers > Custom: replace
   Spaceship's with the four `name_servers` from step 1, exactly, and save. It usually takes effect within an hour
   (up to 48). Check with `nslookup -type=NS kartaa.co.in` (it should list the `awsdns` names). The deploy's
   certificates are validated through these name servers, so do this before step 6.
3. **Pankaj: Lambda quota.** Service Quotas > AWS Lambda > Concurrent executions: request 156 (free; AWS answers
   in a few days). Until it is approved, set `RESERVE_CONCURRENCY` to `false` below.
4. **Pankaj: GitHub environment.** Repository Settings > Environments > New environment `prod`:
   - Required reviewers: yourself. Deployment branches: `main` only. **Do not skip these two:** the AWS deploy
     role trusts any job that runs in the `prod` environment, so these settings are what keep it to reviewed runs
     from `main`.
   - Environment variables: `AWS_DEPLOY_ROLE_ARN`, `TF_STATE_BUCKET` (step 1), `BUDGET_ALERT_EMAILS`
     (`["you@…"]`), and `RESERVE_CONCURRENCY` = `false` while the quota request is pending. While the AWS account is
     on the Free plan, also set `DB_BACKUP_DAYS` = `1` (the Free plan refuses longer database backups, #653), and
     delete it after moving to a paid plan so backups go back to 35 days. No secrets.
5. **Pankaj approves the first production deploy** (it creates paid AWS resources, about USD 49 a month).
6. **Run it:** Actions > deploy > Run workflow > target `prod`. Approve `plan`, read the plan in the run summary,
   approve `apply`. The apply waits for the certificates (a few minutes once step 2 has taken effect; it gives up
   after 75 minutes, and a re-run picks up where it stopped). It then creates every DNS record, publishes the web
   files and runs the smoke check.
7. **Confirm the emails** AWS sends: the alarm topic subscription and the budget.
8. **Smoke check by hand** (see below).
9. **Pankaj: SES production access.** SES (Mumbai) > Account dashboard > Request production access, for
   `kartaa.co.in`, transactional mail (sign-in codes, invites, reminders). Until AWS approves it, SES only delivers
   to addresses verified in SES. The domain's DKIM, SPF and DMARC records are already in place from step 6.
10. **Pankaj: support mailbox.** The landing page and the app's Help page show `support@kartaa.co.in` (#634), but
    nothing receives mail for `kartaa.co.in` yet: Route 53 has no MX record for it, so mail to that address bounces.
    Create the mailbox with a mail provider, for example Zoho Mail's free plan (check its current limits; it
    hosts one custom domain such as `kartaa.co.in`), and send the records it asks for (its verification TXT, MX and SPF lines) to the
    team: they go into `infra/modules/domain` through a normal PR and the next deploy, not by hand in Route 53, so every
    record of the domain stays in one reviewed place. The provider's SPF line is a separate record on `kartaa.co.in` and does not
    change SES's on `mail.kartaa.co.in`.

## Routine deploy

Merge to `main`, then Actions > deploy > Run workflow (`prod`). Approve the two jobs. The migrator runs inside
the apply, before the API and worker change; a migration error fails the apply and changes nothing else. The web
job deploys only after the apply succeeded.

## Smoke check

The apply job checks `https://api.kartaa.co.in/api/v1/health`, that `https://kartaa.co.in/signin` carries the
Content-Security-Policy naming the API, and that `https://www.kartaa.co.in` redirects. If it fails, check the name
servers at Spaceship first. By hand, after the first deploy and after any risky change:

1. `https://kartaa.co.in/` shows the landing page in a private window; Sign up opens the app.
2. Sign up, sign in, wait 6 minutes (the access token lasts 5) and click around: the session refreshes.
3. Sign out, and sign in again.
4. Create a practice invoice and download its PDF (the renderer works).
5. Upload a small own-invoices file and add it to the returns.
6. Invite a second address (needs SES out of the sandbox, or a verified address).

## Rollback

- **Web files:** revert the change on `main` (a normal PR), then deploy. The web bucket keeps old hashed files, so
  only `index.html` and the landing page change.
- **Backend:** revert the change on `main` (`git revert`, a normal PR), then deploy. Migrations only go forward:
  a revert never undoes one, which is why every migration is additive (destructive ones need an approval
  header, CI checks it). If a migration itself damaged data, restore (below).

## Backups and restore

- RDS keeps automated backups for 35 days (TD-22) with point-in-time restore to any second in that window.
  **While `DB_BACKUP_DAYS` is set (1 on the AWS Free plan, Pankaj's choice 2026-12-08, #653), the window is only
  that many days:** with 1, a restore reaches back one day at most, so damage noticed later than that cannot be
  undone from backups. Check the variable in GitHub (Settings > Environments > `prod`) or the instance's
  "Backup retention period" in the RDS console before promising a restore point. Delete the variable after moving
  the account to a paid plan; the next deploy sets 35 days again.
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
- **Erased businesses and restores (#699, D-160):** a restored database or an S3 old version can bring back a business
  its owner asked to erase. Before pointing the app at a restored instance or copying rows back, list
  `select business_id, erased_at from identity.closure_requests where erased_at is not null` on the **live**
  database and erase each of those again on the restored copy (set the request's `erased_at` back to null there and
  run the worker's `account_closures` task, or call `identity.erase_closed_business`). Never restore an erased
  business's files from an S3 old version.
- **Closed-business erase (#699):** the worker task `account_closures` (schedule `account-closures`, 10:00 IST) logs
  "account closures: N due, N reminded, N erased, N failed". A failed business is retried the next day; the log line
  before it names the business ID and whether the reminder or the erase failed. The schedule ships disabled: enable
  it in the same change as refdata `account.closure.enabled`.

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

Logs: CloudWatch > Log groups > `/aws/lambda/distsaas-prod-<function>`, and `/aws/apigateway/distsaas-prod` for the
API access log. Both are kept for **365 days** in Mumbai (D-155, #697). Do not shorten this: CERT-In's directions of
28 April 2022 ask for 180 days of logs and the DPDP Rules 2025 for one year. Only storage grows with the period, at
about USD 0.03 per GB a month: under Rs 20 a month at test-launch size and about Rs 350 a month at 1,000 active
businesses (estimates from third-party price guides, not a bill). Database logs and the AWS account's activity trail
are not kept beyond AWS's defaults yet (`docs/OPEN_QUESTIONS.md`).

## Incidents

Owner for the test launch: Pankaj. Support contact: `support@kartaa.co.in` (on the landing page and the Help page; needs the mailbox in "First deploy" step 10).

1. **Acknowledge** the alarm or report; note the time.
2. **Stop the harm:** roll back the web files or revert the backend change. If data is exposed or tampered with,
   make the app unreachable first (CloudFront > the distribution > Disable, and in API Gateway set the stage's
   throttle to 0) and keep every log.
3. **Tell the invited businesses** by email what happened and what they should do.
4. **Report:** Indian rules may require reporting a cyber incident or a personal-data breach within hours
   (CERT-In directions, the DPDP Act). The periods found in the legal check of 2026-12-13, from law-firm summaries
   and not yet confirmed by a lawyer: CERT-In within **6 hours** of noticing a listed incident; under the DPDP Rules
   (from about 13 May 2027) tell each affected user and the Data Protection Board without delay, with a detailed
   report to the Board within **72 hours**. Confirm the obligations with a lawyer before launch; this runbook does
   not decide them.
5. **Write it up** within a week: what happened, why, and the fix. File a GitHub issue for each follow-up.

## Secrets

- No long-lived AWS keys exist: GitHub signs in through OIDC for an hour per job.
- The database master password and the app's HMAC keys are generated by Terraform and kept in Parameter Store
  (SecureString). The app reads them at start-up. Nothing is in GitHub.
- The GitHub `prod` environment holds no secrets at all.

## Costs

- AWS: about USD 49 a month for prod (the private network endpoints are the largest line), before GST; budget
  alert at USD 60. Estimates, not a bill.
- Domain and site (D-148): Route 53 hosted zone USD 0.50 a month (about Rs 45) plus USD 0.40 per million DNS
  queries (queries for the alias records to CloudFront and API Gateway are free); CloudFront and the web bucket are inside AWS's free allowance at test-launch traffic (CloudFront: 1 TB
  and 10 million requests a month free; the CloudFront function: 2 million invocations a month free). The
  certificates are free. Estimates from AWS's price pages, not a bill.

## Limits of this setup

- The emulator rehearsal (D-130) cannot run our Lambda code, a real PostgreSQL, CloudFront or Route 53, so the
  first real deploy is also the first test of: the certificates and DNS records, the india-only Deny on VPC functions (check each
  function is created with it; if AWS refuses, stop and fix the policy, never switch the guard off), Cognito's
  real token claims, SES, and the CORS answer on an expired-token 401 from API Gateway.
- The deploy role has least-privilege rights (#574, D-149): only what `infra/modules` and the deploy workflow use,
  IAM limited to `distsaas-prod-*` / `distsaas-staging-*` function roles that must carry `distsaas-function-boundary`,
  and the India-only deny. They are written from the Terraform code, not yet tried against real AWS, so the first
  deploy may stop with `AccessDenied` on an action we missed. If it does: note the action from the log, set
  `deploy_admin_fallback = true` in `infra/bootstrap` (`terraform -chdir=infra/bootstrap apply -var deploy_admin_fallback=true`),
  re-run the deploy, then add the action to `aws_iam_policy.deploy` in a PR and apply bootstrap again without the
  variable so the fallback is off.
- One availability zone for the database and the private endpoints; Multi-AZ is a later decision (TD-22).

## What was rehearsed

- 2026-12-08 (D-148): `terraform test` in `infra/envs/prod` (also in CI): the production root planned with mocked
  AWS for `kartaa.co.in` (site on CloudFront at the domain and www, API on `api.`, both certificates, every DNS
  record including DKIM, MAIL FROM and DMARC), another domain, deploying without reserved concurrency, and a refused
  malformed domain. `node infra/modules/cdn/routing.test.mjs` (also in CI) for the routing and the www redirect.
- 2026-11-29: the landing page and app routing on Cloudflare's runtime (since removed, D-148). The app's sign-in
  page rendered in Chromium under the same CSP with no violations.
