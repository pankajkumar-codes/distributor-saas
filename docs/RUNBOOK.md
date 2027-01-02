# Production runbook

How Kartaa is deployed and operated for the invited test launch (D-131, D-148). One production environment, `prod`;
no staging (2026-11-02). Everything is on AWS; the domain `kartaa.co.in` is registered at Spaceship, which only
points its name servers at Route 53. Nothing here has run against real AWS yet: the first deploy waits for Pankaj's
approval. What was rehearsed, and how, is at the end.

## What runs where

| Piece | Where | Holds tenant data? |
| --- | --- | --- |
| Landing page and web app (static files), `https://www.kartaa.co.in` | S3 (Mumbai, private) behind CloudFront. The bare `kartaa.co.in` and the cloudfront.net name redirect to `www.kartaa.co.in` (#745) | No. Static files only; the browser calls the API directly |
| The company's own area (static files), `https://team.kartaa.co.in` (D-187) | A second private S3 bucket and CloudFront distribution; other host names get 404 | No. Static files only |
| API, `https://api.kartaa.co.in` | API Gateway regional endpoint, Mumbai, not behind CloudFront (D-096) | Yes |
| API, worker, mailer, renderer, migrator, retention | AWS Lambda, Mumbai (`ap-south-1`) | Yes |
| Database | RDS PostgreSQL, Mumbai, private subnets, automated backups for `DB_BACKUP_DAYS` days (35 by default; 1 while on the AWS Free plan) | Yes |
| Uploads, PDFs, exports | S3, Mumbai, KMS-encrypted, versioned | Yes |
| Sign-in | Cognito, Mumbai | Yes (emails) |
| Email sending (`no-reply@kartaa.co.in`) | SES, Mumbai; DKIM, SPF (`mail.kartaa.co.in`) and DMARC records in Route 53 | Yes (the email) |
| DNS | Route 53 hosted zone `kartaa.co.in` (made by `infra/bootstrap`; records by `infra/modules/domain`) | No |
| Certificates | ACM: `api.kartaa.co.in` in Mumbai; `kartaa.co.in` + `www`, and `team.kartaa.co.in`, in us-east-1, because CloudFront only accepts certificates from there | No (public names and keys only) |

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
10. **Our own mailboxes** (`support@`, shown on the landing page and Help (#634), and the owner's `admin@`). They are at
    Zoho Mail, on an account made at zoho.in, so in its India data centre (D-094). Its records are in `infra/envs/prod`
    (`root_mx`, `root_txt`, `mailbox_dkim`), never typed by hand in Route 53. After the deploy that brings them, press
    **Verify all records** on Zoho's DNS Mapping page and send a test email to each mailbox. To move to another provider,
    or for another domain:
    1. Sign up for the domain and get the provider's verification TXT value. Add it to `root_txt`, merge, deploy, verify.
    2. Create the mailboxes, and put the provider's MX, SPF and DKIM values in the same three settings. A name holds one
       TXT record set, so SPF goes in `root_txt` beside the verification value, and only one SPF value is allowed. SES's
       own MX and SPF are on `mail.kartaa.co.in` and stay as they are. Merge and deploy.
    `own_mailboxes = true` lets the app email our own domain. While it is false the mailer drops that mail with a log line,
    because without mailboxes it could only bounce, and bounces count against our SES sending.
11. **Pankaj: first owner of the team area** (D-187), once step 10 is done and the owner's mailbox
    receives mail. The email is typed here, never kept in the repository. In AWS CloudShell (Mumbai), signed in as
    `pankaj-admin`:
    ```sh
    aws lambda invoke --function-name distsaas-prod-migrator --cli-binary-format raw-in-base64-out \
      --payload '{"action": "add_first_owner", "email": "NAME@DOMAIN"}' /dev/stdout
    ```
    `"ok": true` opens an invitation for 7 days. A customer's email is refused with the reason, and so is a second
    owner. Then open `https://team.kartaa.co.in`, choose **Set up your account**, set the password with the code sent to
    that mailbox, and turn on two-step sign-in. From then on the owner adds people on the Team page.
    While SES is in its sandbox, only mail to addresses or domains verified in SES arrives: a hire on another domain
    gets no invitation or code until production access (step 9).

### The owner lost the phone with the authenticator app

Anyone else is removed and added again by the owner on the Team page. Nobody can do that for the owner, so whoever holds
the AWS account turns the second step off in Cognito (CloudShell, Mumbai; the pool id is the deploy's `user_pool_id`):

```sh
aws cognito-idp admin-set-user-mfa-preference --user-pool-id POOL_ID --username OWNER_EMAIL \
  --software-token-mfa-settings Enabled=false,PreferredMfa=false
```

The owner then signs in with the password alone and, on Support > Your two-step sign-in, turns it off and on again with
the new phone.

## Routine deploy

Merge to `main`, then Actions > deploy > Run workflow (`prod`). Approve the two jobs. The migrator runs inside
the apply, before the API and worker change; a migration error fails the apply and changes nothing else. The web
job deploys only after the apply succeeded.

## Smoke check

The apply job checks `https://api.kartaa.co.in/api/v1/health`, that `https://www.kartaa.co.in/signin` carries the
Content-Security-Policy naming the API, and that `https://kartaa.co.in/signin` answers a 301 to the www address. If it fails, check the name
servers at Spaceship first. By hand, after the first deploy and after any risky change:

1. `https://www.kartaa.co.in/` shows the landing page in a private window; Sign up opens the app. `https://kartaa.co.in/`
   lands on the www address.
2. Sign up, sign in, wait 6 minutes (the access token lasts 5) and click around: the session refreshes.
3. Sign out, and sign in again.
4. Create a practice invoice and download its PDF (the renderer works).
5. Upload a small own-invoices file and add it to the returns.
6. Invite a second address (needs SES out of the sandbox, or a verified address).

## Rollback

- **Fastest (item 31, #756):** Actions > deploy > Run workflow, and put an earlier commit of `main` in the
  "Roll back" box. Take it from the summary of the last green deploy run (every run names the commit it deployed;
  a failed run's summary says the same steps). The plan, review and apply are the same as a normal deploy. Only a
  commit already on `main` is accepted (`scripts/deploy/pick_commit.sh`). It puts back that commit's code, web files
  and infrastructure, so read the plan for anything it destroys. It does **not** put back the database: migrations
  only go forward, and refdata rows (tax rates, feature switches) are never deleted, so the ones already loaded
  stay. To undo a bad switch or rate, add a new refdata entry on `main` and deploy. Then revert the bad change on
  `main` with a normal PR, so the next normal deploy does not bring it back. A commit from before this option
  existed is refused if its refdata differs from main's; use the revert below for those.
  An earlier commit that asks for version 5 of the AWS Terraform provider is deployed with version 6 (D-230): the
  state can't be read by 5 any more, and the workflow makes that change itself.
  The database keeps its version and settings from `main` on a rollback, because AWS can't take a PostgreSQL version
  back ("Database version upgrade" below).
- **Web files:** revert the change on `main` (a normal PR), then deploy. The web bucket keeps old hashed files, so
  only `index.html` and the landing page change.
- **Backend:** revert the change on `main` (`git revert`, a normal PR), then deploy. Migrations only go forward:
  a revert never undoes one, which is why every migration is additive (destructive ones need an approval
  header, CI checks it). If a migration itself damaged data, restore (below).

## Database version upgrade

Raising `engine_version` in `infra/modules/database` upgrades the live database during the deploy (D-230: 16 to 18).
AWS can't undo it: "After an upgrade is complete, you can't revert to the previous version of the DB engine"
([AWS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_UpgradeDBInstance.PostgreSQL.html)). Going back
means restoring a snapshot, which loses everything entered after it. So the
deploy starts only once the snapshot below shows "Available". The upgrade to 18 goes out with everything merged since
39374d0 (Pankaj, 2027-01-02: one final deploy); #988's text holds that deploy's plan list.

**Before the deploy** (AWS console, Mumbai):

1. RDS > Databases > `distsaas-prod`: status "Available". Note the engine version, such as 16.16.
2. Check that AWS offers an upgrade from it. In CloudShell, with your version in place of 16.16:

   ```sh
   aws rds describe-db-engine-versions --engine postgres --engine-version 16.16 \
     --query 'DBEngineVersions[0].ValidUpgradeTarget[].EngineVersion' --output text
   ```

   The list must hold at least one 18 version. If it is empty, stop.
3. RDS > Snapshots > Take snapshot: instance `distsaas-prod`, name `before-pg18-<date>`. Wait for "Available".
4. Only then press deploy. Enter nothing after the snapshot: going back to it would lose that.

**In the plan:** the database instance is updated in place (`engine_version`, `parameter_group_name`) and one parameter
group is added and one removed. If the plan says the database instance is destroyed or replaced, do not approve it.

**During the deploy:** the site opens, but signing in, saving and reading fail until the upgrade ends. AWS states that
upgrades need downtime and gives no length for a database like ours; allow an hour with nobody working. The deploy
waits for it. RDS also takes its own snapshot before it starts.

**If the deploy stops halfway:** the database is never undone and the old app runs on 18, so nothing is urgent. Wait until
the RDS page says "Available", then run the deploy again with the "commit" box empty. It finishes what is left. Its plan
has other numbers than the first one; the settings group marked "(deposed object ...) will be destroyed" is the old one
and is normal. The database instance must still never be replaced or destroyed.

**If that second run says "Error acquiring the state lock":** the deploy's AWS sign-in lasts one hour. A longer upgrade goes
on without it, but the deploy can no longer remove its own lock file. **Pankaj: ask us before doing this, and send a
screenshot of the message.** Deleting the lock while a deploy is running can damage the record of what is in AWS.

1. GitHub > Actions > deploy: no run is in progress or waiting for review.
2. RDS > Databases > `distsaas-prod`: "Available".
3. AWS console > S3 > Buckets > the bucket named in GitHub (Settings > Environments > `prod` > Environment variables >
   `TF_STATE_BUCKET`) > folder `prod/`.
4. Tick **only** `terraform.tfstate.tflock`, then Delete. Never touch `terraform.tfstate`, the file beside it: it is the
   record itself.
5. Run the deploy again.

**After:** the RDS page says "Available" and 18.x. Sign in, open an old invoice, make a practice invoice and download
its PDF.

**If AWS refuses or fails the upgrade:** the deploy stops with an error. AWS runs checks first and writes what stopped it to
`pg_upgrade_precheck.log`, under the instance's "Logs & events".

1. Don't deploy again, and **don't use the "commit" box**: a rollback takes the database settings from `main`, so it would try
   the same upgrade again.
2. RDS > Databases > `distsaas-prod`: send us the status and the engine version. If it says "Available" and 16.x, the old app
   is still running on it; only the PDF maker and the mailer may already be new, and both work with it.
3. We open a PR that sets `engine_version` back to "16" on `main`. Once that is merged, both a deploy and the "commit" box
   work again.
4. If the status is not "Available", or the data looks wrong, restore the snapshot (below).

**To undo the app but keep 18:** the "commit" box ("Rollback" above). The database stays on 18. 39374d0 was tested on it.

**To go back to 16 after it succeeded:** restore the snapshot as a new instance ("Restore a database" below). It never
replaces the live one. Then a reviewed PR points the app at it with `engine_version` 16.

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
| `*-api-p95-latency` | The slowest 5% of API answers took over 3 seconds in 3 of 5 five-minute periods (#755) | New instances or a slow request: the check below |
| `*-db-cpu` | Database above 80% CPU for 15 minutes | RDS console > Monitoring; a heavy report or a loop |
| `*-retention-errors` | A retention run failed | The retention log names the rule |
| Budget | Spend forecast above 80% or actual above 100% of USD 60 | Billing > Cost Explorer by service |

**Files that stay on "Reading" (#945).** The worker takes at most 5 jobs at once. A try that fails logs "message ... failed
on try N (reason); next try in S s". The sweep logs "sending N waiting job(s) again". This lists both for the last hour, with
error names only:

```
aws logs filter-log-events --region ap-south-1 --log-group-name /aws/lambda/distsaas-prod-worker \
  --start-time $(( ($(date +%s) - 3600) * 1000 )) --filter-pattern '{ $.level = "ERROR" || $.level = "WARNING" }' \
  --output json | jq -r '.events[].message | fromjson | [.timestamp, .message, (.errorMessage // "")] | @tsv'
```

**Slow answers (`*-api-p95-latency`).** With few users, a handful of requests set this number, so new Lambda instances
after a quiet spell or a deploy can trip it (#788). To tell them from a slow request, run this in CloudShell (Mumbai),
which prints time, start-up ms, answer ms and memory used for each request of the last hour. It shows no customer data.

```
aws logs filter-log-events --region ap-south-1 --log-group-name /aws/lambda/distsaas-prod-api \
  --start-time $(( ($(date +%s) - 3600) * 1000 )) --filter-pattern '{ $.type = "platform.report" }' \
  --query 'events[].message' --output json |
  jq -r '.[] | fromjson | [.time, (.record.metrics.initDurationMs // 0), .record.metrics.durationMs, .record.metrics.maxMemoryUsedMB] | @tsv'
```

Start-up above 0 is a new instance. A high answer time with start-up 0 is a slow request: look for its time in the API log.

Logs: CloudWatch > Log groups > `/aws/lambda/distsaas-prod-<function>`, and `/aws/apigateway/distsaas-prod` for the
API access log. Both are kept for **365 days** in Mumbai (D-155, #697). Do not shorten this: CERT-In's directions of
28 April 2022 ask for 180 days of logs and the DPDP Rules 2025 for one year. Only storage grows with the period, at
about USD 0.03 per GB a month: under Rs 20 a month at test-launch size and about Rs 350 a month at 1,000 active
businesses (estimates from third-party price guides, not a bill). Database logs and the AWS account's activity trail
are not kept beyond AWS's defaults yet (`docs/OPEN_QUESTIONS.md`).

## Incidents

Owner for the test launch: Pankaj. Support contact: `support@kartaa.co.in` (on the landing page and the Help page; needs the mailbox in "First deploy" step 10).

This is the written procedure the legal check of 2026-12-13 asked for (#710). The reporting periods and duties in
it come from law-firm summaries of the rules, not from a lawyer's advice to Kartaa; a lawyer must confirm them
before the paid launch (`docs/OPEN_QUESTIONS.md`, OQ-LOG-1). Nothing here decides a legal obligation.

**What counts.** Any of: someone reached data or a system they had no right to; data was shown to the wrong
business, changed, lost or published; malicious code or a stolen credential; the site defaced; an attack that
takes the service down; a credential or key exposed (in a log, a commit, a screenshot). A plain outage with no
sign of an attacker and no data shown, changed or lost is an outage: do steps 1, 2, 3 and 8 only.

**The clock.** It starts when you first notice or are told, not when you are sure. Write that time down first.

1. **Open a record at once.** A private note (not a public GitHub issue while details are sensitive) with: the
   time you noticed, in IST; who told you; what you saw; every action after that with its time. Keep it going
   to the end. This record is what every report is written from.
2. **Stop the harm.** Roll back the web files or revert the backend change ("Rollback" above). If data is
   exposed or tampered with, make the app unreachable first (CloudFront > the distribution > Disable, and in API
   Gateway set the stage's throttle to 0). If a credential or key leaked, treat it as
   used: replace it before anything else ("Secrets" below says where each one lives; no written rotation steps
   exist yet, so file that as a follow-up in step 8).
3. **Keep the evidence.** Do not delete or shorten any log group, do not empty a bucket, do not destroy the
   database; take a manual RDS snapshot before any repair that writes data. Logs are kept 365 days (D-155), so
   nothing expires during an investigation. Note the request ids, business ids and times involved; do not copy
   customer data into the record.
4. **Work out the reach.** Which businesses, which kinds of data (sign-in emails, GSTINs, invoices, customer
   names and addresses, uploaded files), from when to when, and whether data left the system or was only at risk.
   The API access log (`/aws/apigateway/distsaas-prod`) and the audit records (`platform.audit_log`) answer
   most of this. Say "not known yet" where it is not known.
5. **Report to CERT-In within 6 hours of noticing**, if the incident is of a kind in Annexure I of CERT-In's
   directions of 28 April 2022 (the list under "What counts" covers the kinds that fit Kartaa). The 6 hours run
   from step 1's time, and a first report may be partial. Send what is known: what happened, when it was
   noticed, the systems affected, what has been done, and a contact person. The directions name
   `incident@cert-in.org.in` and a reporting form on `cert-in.org.in`; open that site and use the address, phone
   number and form shown there on the day, because they can change. Record the time the report was sent.
6. **Tell the affected businesses**, by email from the support address, in plain words: what happened, which of
   their data was involved, what we have done, what they should do (for example change their password, check
   recent invoices), and whom to contact. Do this without waiting for the full write-up. From about 13 May 2027
   the DPDP Rules 2025 make this a duty for a personal-data breach, together with telling the Data Protection
   Board without delay and sending the Board a detailed report within **72 hours** of becoming aware.
7. **Call a lawyer** the same day for any incident that reached step 5 or 6. Whether a report was due, and what
   else is owed (for example under a contract), is their call.
8. **Write it up within a week:** the timeline from the record, the cause, the reach, the fix, and what stops it
   happening again. File a GitHub issue for each follow-up. Keep the record and the reports sent.

Once a year, and after any change to the hosting, read this section through and check that the contact details
on `cert-in.org.in` and the alarm email subscriptions still work.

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
- The company's own area (D-187): the same free allowances cover it (they are per account), its DNS is in the same
  zone and its certificate is free, so only a few megabytes of S3 storage and its requests are added: cents a month.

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
  malformed domain. `node infra/modules/cdn/routing.test.mjs` (also in CI) for the routing and the redirect to the canonical name
  (www since #745).
- 2026-11-29: the landing page and app routing on Cloudflare's runtime (since removed, D-148). The app's sign-in
  page rendered in Chromium under the same CSP with no violations.
