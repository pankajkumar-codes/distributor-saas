# Testing against the AWS emulator

Decision (Pankaj, 2026-11-17, D-075): test AWS-facing code against the emulator first. No real AWS actions and no staging spend until he says so. Build of the setup below approved 2026-11-28 (CEO, D-123, issue #498).

## Results (2026-11-28, emulator commit `96996ff5`, run in a cloud build machine)
Everything below ran against an emulator built from source on the same machine, with usage reporting off and signature checks off. Nothing reached real AWS.

| What | Result |
|---|---|
| `make emulator-smoke` (our real adapters) | **19 of 19 steps pass**: S3 put, head, read, presigned GET and POST, delete; SQS send and receive; a message that fails twice moves to the dead-letter queue; Parameter Store SecureString read through `platform_common`; Cognito pool and client, sign-up, sign-in, refresh and global sign-out through the app's own `CognitoAuthProvider`, and the access token carries `sub`, `token_use`, `client_id`, `origin_jti`, `jti`, `exp`; SES v2 identity verification and send |
| Practice `terraform apply` (`infra/envs/emulator`) | **Passes from empty: 94 resources in 72 s.** A second `plan` shows no changes, and `destroy` removes all 94. VPC, subnets, security groups, the four VPC endpoints, S3 with KMS, versioning, lifecycle and CORS, the three queues and their DLQs, SSM, Cognito, the six Lambda functions with their roles, logs and three SQS triggers, API Gateway with its JWT authorizer, EventBridge schedules, SNS, the DLQ alarms and the budget |
| Wiring after the apply | An HTTP call to the API Gateway URL reaches the API function and returns 200; a direct Lambda invoke returns 200; a message sent to the jobs queue is taken by the worker's SQS trigger within seconds and the run shows in its CloudWatch log |

What these results do not prove: our own Lambda code running (see the gaps), RDS, CloudFront, real email delivery, and anything about speed, memory or cost.

## What the emulator cannot do for us (checked in its source, 2026-11-23)
- **It cannot run our Lambda code.** It runs a function's Python in its own interpreter (RustPython) and cannot start containers. Our functions need compiled libraries (pydantic-core under FastAPI, the psycopg driver, WeasyPrint with cairo and pango), which that interpreter cannot load. The practice apply therefore deploys small placeholder zips (`scripts/emulator_packages.py`). Our real code keeps running in the demo's containers (the same images as the Lambda runtime) and is first run on Lambda at the first staging deploy.
- **Its RDS is SQLite**, translating SQL; no row-level security, schemas or grants. The stack's `emulator = true` leaves RDS out; the database stays the local PostgreSQL 16 the demo and CI use.
- **CloudFront** is left out (`emulator = true`): it serves the web files only and is not tenant-data infrastructure.
- **The migrator is not invoked** during the emulator apply (it would need our real code and a database).

## Differences we hit, and what we did
| Difference | Real AWS | What we did |
|---|---|---|
| The emulator's Lambda checks a VPC function's role without the region in the request context, so our `india-only` Deny (any call outside ap-south-1/2) refused `CreateFunction` for every VPC function. `SimulatePrincipalPolicy` confirmed it: Deny without `aws:RequestedRegion`, Allow with `ap-south-1`. | The region is in the request context, so the Deny does not apply. To confirm on the first staging apply. | `region_guard` on the function module, `false` only when the stack runs with `emulator = true`. Staging and prod keep the Deny (a test checks they never set `emulator`). |
| The emulator refuses any request body over 16 MB (413). | Direct zip upload allows 50 MB. | Placeholder zips for the emulator. **Note for staging:** our `app.zip` is about 43 MB, 86% of the 50 MB direct-upload limit; once it passes 50 MB the deploy must upload through S3. |
| SES: a new identity is PENDING for a few seconds, and a sandbox account may send only between verified addresses. | Same rules (verification waits for the owner's click). | The smoke test verifies the sender and the recipient and waits for SUCCESS. |
| The provider must look up the account id: `aws_budgets_budget` sends an empty account id otherwise. | Same. | The emulator root keeps the account lookup (the emulator answers STS). |
| An API Gateway stage is served on its own port of the emulator (for example `https://127.0.0.1:39157/_aws/execute-api/<id>`). | A regional `execute-api` host. | Nothing. In Docker only port 9297 is published, so the stage URL answers inside the container only; the apply itself is unaffected. |

## How to run it
1. Start the emulator: `./demo.sh emulator` (Windows: `.\demo.ps1 emulator`). It builds the emulator in Docker the first time (`demo/emulator/`), then starts it on `https://127.0.0.1:9297`, reachable from this computer only, with usage reporting off (`--telemetry off`) and signature checks off (`--auth off`, so the fixed dummy keys work). Its certificate is written under `build/emulator/`. `./demo.sh stop` stops it.
   - **First build: about 2.5 hours on 4 cores, about 30 GB of Docker disk, and at least 14 GB of memory for Docker** (building the router crate peaked at 13.2 GB). On Windows set `memory=16GB` in `%UserProfile%\.wslconfig` and run `wsl --shutdown` before building, or the build is killed. Not tried on Docker yet: the build machine had no Docker, so the Dockerfile is the same steps as the tested build, not a tested image.
2. Point the tools at it:
   `export AWS_ENDPOINT_URL=https://127.0.0.1:9297 AWS_CA_BUNDLE=<build/emulator/9297/ca.pem> AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=ap-south-1`
3. `make emulator-smoke`. It refuses any endpoint that is not on this computer.
4. Practice apply:
   `python3 scripts/emulator_packages.py`
   `terraform -chdir=infra/envs/emulator init`
   `terraform -chdir=infra/envs/emulator apply -var ca_bundle=$AWS_CA_BUNDLE`
   then `terraform -chdir=infra/envs/emulator destroy -var ca_bundle=$AWS_CA_BUNDLE`. The state stays in that folder (git-ignored). The root accepts only an endpoint on this computer and always uses the dummy keys, so it cannot reach real AWS even with real credentials in the shell.

The emulator is not in CI: building it needs more memory than a standard runner has. CI validates `infra/envs/emulator` with the other roots, and `tests/tools/test_infra_emulator.py` checks that every service the stack uses has a local endpoint.

## Keeping it current
- The Dockerfile pins one emulator commit. To move it, change `EMULATOR_COMMIT`, rebuild, and rerun steps 3 and 4.
- A new AWS service in `infra/` needs its endpoint in `infra/envs/emulator/main.tf` (the test fails otherwise) and its crate in `SERVICES` in `demo/emulator/trim.py`.

## What stays on real AWS (first staging deploy)
Our code on Lambda (arm64, memory, timeouts, WeasyPrint timing, cold starts), RDS with IAM database logins and grants, CloudFront, the `india-only` Deny with VPC functions (row 1 above), uploads of the real zips, SES domain verification and leaving the sandbox, Cognito's hosted behaviour and email delivery, and the restore test. They wait for Pankaj's approval of staging spend.

## About the emulator
`github.com/aws/aws-emulator`, published by AWS, CC0-1.0 (its `vendor/` folder Apache-2.0). One program serving many AWS APIs on one HTTPS endpoint; no AWS account. AWS says it is for building and testing only, not production or security testing. One Rust crate per service (about 450); a full build wants about 100 GB, so `demo/emulator/trim.py` keeps the 18 services we use and the crates they depend on (121). It does not accept pull requests. Its usage reporting is on by default; we always turn it off.

History: 2026-11-17 adopted (D-075) from the README; 2026-11-18 cloned, but the scratch build and the Terraform provider mirror were refused by a session permission check; 2026-11-23 source read (the Lambda and RDS findings above); 2026-11-28 built and run (this page). The `moto` library remains a fallback for adapter tests only; it was not needed.
