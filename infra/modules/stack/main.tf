# The whole environment. envs/staging and envs/prod call this with different sizes.
# Deployables (TD-1, HLD §4): the API and worker Lambdas share app.zip, the mailer runs
# outside the VPC with SES only, the migrator applies migrations as the master, and the
# PDF renderer runs from its own renderer.zip (TD-1(b) amendment, D-042).

terraform {
  required_providers {
    aws    = { source = "hashicorp/aws" }
    random = { source = "hashicorp/random" }
  }
}

variable "env" { type = string }
variable "project" {
  type    = string
  default = "distsaas"
}
variable "web_origins" {
  description = "The app's origin first (APP_ORIGIN), e.g. https://app.example.in. Before a domain exists, the CloudFront URL from the first apply."
  type        = list(string)
}
variable "skip_refdata" {
  description = "Set by a rollback deploy only (#756): the migrator leaves the loaded refdata as it is, because an earlier commit's files would be refused."
  type        = bool
  default     = false
}
variable "api_p95_alarm_ms" {
  description = "Alarm when the API's p95 answer time stays above this many milliseconds (#755)."
  type        = number
  default     = 3000
  validation {
    condition     = var.api_p95_alarm_ms >= 500 && var.api_p95_alarm_ms <= 29000
    error_message = "Between 500 ms and API Gateway's 29 s limit."
  }
}
variable "cdn_aliases" {
  type    = list(string)
  default = []
}
variable "cdn_certificate_arn" {
  type    = string
  default = ""
}
variable "team_domain" {
  description = "Host name of the company's own area (D-187), e.g. team.example.in: a second static site beside the customers' one. Empty: no such site, and the API accepts no company sign-in."
  type        = string
  default     = ""
}
variable "team_certificate_arn" {
  description = "Certificate for team_domain, in the region CloudFront takes certificates from (infra/modules/domain makes it)."
  type        = string
  default     = ""
}
variable "api_domain" {
  description = "Custom domain for the API, a sibling of the web name (api.example.in), served by a regional API Gateway endpoint in Mumbai, not CloudFront (D-094). Empty until the domain is chosen: the API is then on its execute-api name, a different site from the web files, so sign-in's refresh cookie does not work. Set it before staging is used."
  type        = string
  default     = ""
}
variable "api_certificate_arn" {
  description = "ACM certificate for api_domain, issued in ap-south-1, the same region as the API."
  type        = string
  default     = ""
}
variable "packages_dir" {
  description = "Directory holding app.zip and migrator.zip (scripts/build_lambda.sh) and renderer.zip (scripts/build_renderer.py)"
  type        = string
}
variable "git_sha" {
  description = "Commit being deployed; the migrator records it with each refdata load"
  type        = string
  default     = "unknown"
}
variable "db_instance_class" {
  type    = string
  default = "db.t4g.micro"
}
variable "db_backup_retention_days" {
  description = "Days of automated database backups (TD-22: 35). The AWS Free plan refuses more than it allows (#653)."
  type        = number
  default     = 35
}
variable "db_multi_az" {
  type    = bool
  default = false
}
variable "deletion_protection" {
  type    = bool
  default = true
}
variable "allow_test_password_login" {
  description = "Allow command-line password sign-in for test users. Keep false in prod."
  type        = bool
  default     = false
}
variable "reserved_concurrency" {
  description = "TD-6 caps per function (api 40, worker 10, migrator 1). Null leaves every function unreserved, for accounts whose Lambda concurrency quota is too small to reserve from."
  type = object({
    api      = number
    worker   = number
    mailer   = number
    migrator = number
  })
  default = null
}
variable "worker_max_concurrency" {
  description = "Most jobs run at once, set on the jobs queue's trigger (#945, D-221). A zip of reports queues dozens of jobs together; without a cap one worker starts for each, and on 29-Dec-2026 25 of them timed out connecting to the database at once. It caps without reserving."
  type        = number
  default     = 5
}
variable "render_max_concurrency" {
  description = "Most PDF renders at once, set on the render queue's trigger (D-042). It caps without reserving, so TD-6's quota of 156 is unchanged."
  type        = number
  default     = 5
}
variable "mail_domain" {
  description = "Domain SES sends from, once chosen. Empty: no SES identity, and the mailer may send nothing."
  type        = string
  default     = ""
}
variable "own_mailboxes" {
  description = "True once mail_domain can receive mail (its MX records are in infra/modules/domain and support@ exists). Until then the mailer sends nothing to that domain: such mail could only bounce."
  type        = bool
  default     = false
}
variable "monthly_budget_usd" {
  type = number
}
variable "budget_alert_emails" {
  type = list(string)
}
variable "permissions_boundary_arn" {
  description = "IAM policy every function role is created with as its permissions boundary (#574). The deploy role may only create roles that carry it. Null in the emulator."
  type        = string
  default     = null
}
variable "bill_reader_profile" {
  description = "The AI bill reader's Bedrock model id (#595, D-134, #715): the India in-country inference profile, which must also be on the allowlist in platform_common/regions.py. Empty leaves the reader unconfigured and adds no bedrock-runtime endpoint."
  type        = string
  default     = ""
}
variable "emulator" {
  description = "Practice apply against the local AWS emulator only (infra/envs/emulator, docs/AWS_EMULATOR.md). True leaves out RDS (the emulator's is SQLite, not PostgreSQL) and CloudFront, and does not invoke the migrator (the emulator cannot run our Lambda code). Never true for staging or prod."
  type        = bool
  default     = false
}

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  name     = "${var.project}-${var.env}"
  app_zip  = "${var.packages_dir}/app.zip"
  vpc      = { subnet_ids = module.network.private_subnet_ids, security_group_ids = [module.network.lambda_security_group_id] }
  reserved = var.reserved_concurrency == null ? { api = -1, worker = -1, mailer = -1, migrator = -1 } : var.reserved_concurrency
  # The presigned POST goes to the bucket's regional host (R1-M3), so the web CSP names it (CloudFront's policy).
  upload_origin = "https://${module.storage.bucket}.s3.${data.aws_region.current.region}.amazonaws.com"
  # The static web files and the landing page are on CloudFront + S3 (D-148); the emulator has no CloudFront.
  cloudfront = !var.emulator
  # The company's own area (D-187): its origin is told to the API (its own sign-in cookie, CORS) and to nothing else.
  team_origins = var.team_domain == "" ? [] : ["https://${var.team_domain}"]
}

module "network" {
  source = "../network"
  name   = local.name
  # The AI bill reader (#715) calls Bedrock from the worker inside the VPC: one more interface endpoint, about
  # USD 8-10 a month in one AZ, only where a reader profile is set.
  interface_endpoints = concat(["sqs", "ssm", "cognito-idp"], var.bill_reader_profile == "" ? [] : ["bedrock-runtime"])
}

# These three became optional for the emulator run; the moves keep the addresses an
# existing staging or prod state already holds, so nothing is replaced.
moved {
  from = module.database
  to   = module.database[0]
}
moved {
  from = module.cdn
  to   = module.cdn[0]
}
moved {
  from = aws_lambda_invocation.migrate
  to   = aws_lambda_invocation.migrate[0]
}

module "database" {
  count                 = var.emulator ? 0 : 1
  source                = "../database"
  name                  = local.name
  subnet_ids            = module.network.private_subnet_ids
  security_group_id     = module.network.database_security_group_id
  instance_class        = var.db_instance_class
  multi_az              = var.db_multi_az
  deletion_protection   = var.deletion_protection
  backup_retention_days = var.db_backup_retention_days
}

module "auth" {
  source               = "../auth"
  name                 = local.name
  allow_password_login = var.allow_test_password_login
  deletion_protection  = var.deletion_protection
}

module "storage" {
  source       = "../storage"
  name         = local.name
  cors_origins = var.web_origins
}

# Jobs (TD-3): visibility = the worker's timeout + 1 minute, the same as its lease (HLD §7).
module "jobs" {
  source                     = "../queue"
  name                       = "${local.name}-jobs"
  visibility_timeout_seconds = 960
}

# Mail (HLD §7, RM2-28): codes expire in 10 minutes, so the queue keeps a message for 15
# and its DLQ for an hour; a code never lives longer than that anywhere.
module "mail" {
  source                     = "../queue"
  name                       = "${local.name}-mail"
  visibility_timeout_seconds = 60
  message_retention_seconds  = 900
  dlq_retention_seconds      = 3600
}

# Keys the app signs with. Generated here and kept in Parameter Store (free) as
# SecureStrings; the API reads them at start-up through the ssm endpoint.
resource "random_password" "app_key" {
  for_each = toset(["code-hmac-key", "rate-hmac-key"])
  length   = 64
  special  = false
}

resource "aws_ssm_parameter" "app_key" {
  for_each = random_password.app_key
  name     = "/${local.name}/app/${each.key}"
  type     = "SecureString"
  value    = each.value.result
}

resource "aws_sesv2_email_identity" "mail" {
  count          = var.mail_domain == "" ? 0 : 1
  email_identity = var.mail_domain
}

# Bounces go to mail.<domain> instead of amazonses.com, so SPF passes on our own name and DMARC aligns (D-148;
# the MX and SPF records are in infra/modules/domain). Until those records resolve, SES uses its own name.
resource "aws_sesv2_email_identity_mail_from_attributes" "mail" {
  count                  = var.mail_domain == "" ? 0 : 1
  email_identity         = aws_sesv2_email_identity.mail[0].email_identity
  mail_from_domain       = "mail.${var.mail_domain}"
  behavior_on_mx_failure = "USE_DEFAULT_VALUE"
}

locals {
  # On the emulator the database is the local PostgreSQL (./demo.sh or make db-up), not RDS,
  # so these are fixed local values with nothing behind the resource id.
  db = var.emulator ? {
    address                       = "127.0.0.1"
    port                          = 5432
    db_name                       = "saas"
    resource_id                   = "db-emulator-local"
    master_username               = "postgres"
    master_password_parameter     = "/${local.name}/db/master-password"
    master_password_parameter_arn = "arn:aws:ssm:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:parameter/${local.name}/db/master-password"
    } : {
    address                       = module.database[0].address
    port                          = module.database[0].port
    db_name                       = module.database[0].db_name
    resource_id                   = module.database[0].resource_id
    master_username               = module.database[0].master_username
    master_password_parameter     = module.database[0].master_password_parameter
    master_password_parameter_arn = module.database[0].master_password_parameter_arn
  }
  db_env = {
    PLATFORM_ENV = var.env
    DB_HOST      = local.db.address
    DB_PORT      = tostring(local.db.port)
    DB_NAME      = local.db.db_name
  }
  # Read by nothing in the app: referencing the migrator's invocation is what makes
  # Terraform update the API and worker only after the migrations ran (HLD §11).
  after_migrations = var.emulator ? {} : { MIGRATION_RUN = substr(sha256(aws_lambda_invocation.migrate[0].result), 0, 12) }
  queue_env = {
    JOBS_QUEUE_URL = module.jobs.url
    MAIL_QUEUE_URL = module.mail.url
    UPLOADS_BUCKET = module.storage.bucket
  }
  api_env = merge(local.db_env, local.queue_env, local.after_migrations, {
    AUTH_ISSUER          = module.auth.issuer
    AUTH_CLIENT_ID       = module.auth.client_id
    COGNITO_USER_POOL_ID = module.auth.user_pool_id
    APP_ORIGIN           = var.web_origins[0]
    CODE_HMAC_KEY_PARAM  = aws_ssm_parameter.app_key["code-hmac-key"].name
    RATE_HMAC_KEY_PARAM  = aws_ssm_parameter.app_key["rate-hmac-key"].name
  }, var.team_domain == "" ? {} : { TEAM_ORIGIN = local.team_origins[0] })
  # Jobs sign nothing today, so the worker gets no keys and no Parameter Store access.
  # RENDER_QUEUE_URL: the worker asks the PDF renderer for documents (D-042).
  # APP_ORIGIN: the link in the due-date reminder emails (#616).
  # The AI bill reader's India profile goes on the worker only (#595, #715); left out when none is set.
  worker_env = merge(local.db_env, local.queue_env, local.after_migrations, { DB_CONNECT_TIMEOUT_S = "30", RENDER_QUEUE_URL = module.render.url, APP_ORIGIN = var.web_origins[0] },
  var.bill_reader_profile == "" ? {} : { BILL_READER_PROFILE = var.bill_reader_profile })
  # Every area but render-input, which the worker writes and only the renderer reads
  # (D-042, worker_render_statements below).
  app_areas = [for a in module.storage.areas : a if a != "render-input"]
  object_statements = [
    # No DeleteObject here: the API deletes no file; lifecycle rules expire uploads. Only the worker erases (below).
    { Effect = "Allow", Action = ["s3:GetObject", "s3:PutObject"], Resource = [for a in local.app_areas : "${module.storage.bucket_arn}/${a}/b/*"] },
    # Without ListBucket a missing key reads as 403, not 404 (S3ObjectStore.head).
    { Effect = "Allow", Action = ["s3:ListBucket"], Resource = [module.storage.bucket_arn], Condition = { StringLike = { "s3:prefix" = [for a in local.app_areas : "${a}/b/*"] } } },
    { Effect = "Allow", Action = ["kms:GenerateDataKey", "kms:Decrypt"], Resource = [module.storage.kms_key_arn] },
  ]
  send_statements = [
    { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = [module.jobs.arn, module.mail.arn] },
  ]
  # The worker writes a render input and sends its key to the render queue (D-042). It
  # never reads an input back; the API reads the PDF under documents/ with the grants above.
  worker_render_statements = [
    { Effect = "Allow", Action = ["s3:PutObject"], Resource = ["${module.storage.bucket_arn}/render-input/b/*"] },
    { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = [module.render.arn] },
  ]
  # Erasing a closed business on day 30 (issue #699 part 3): the worker deletes every object under each app area's
  # <area>/b/<business>/ (S3ObjectStore.delete_business). Only the worker; the API still deletes nothing. No
  # DeleteObjectVersion: an old version stays until its area's lifecycle rule expires it.
  # The AI bill reader (#715): only the India profile and the Claude model it routes to in Mumbai and Hyderabad. The
  # function role's india-only guard and the boundary refuse any other region whatever this says.
  worker_bedrock_statements = var.bill_reader_profile == "" ? [] : [
    {
      Effect = "Allow"
      Action = ["bedrock:InvokeModel"]
      Resource = concat(
        ["arn:aws:bedrock:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:inference-profile/${var.bill_reader_profile}"],
        [for r in ["ap-south-1", "ap-south-2"] : "arn:aws:bedrock:${r}::foundation-model/${trimprefix(var.bill_reader_profile, "in.")}"],
      )
    },
  ]
  worker_erase_statements = [
    { Effect = "Allow", Action = ["s3:DeleteObject"], Resource = [for a in local.app_areas : "${module.storage.bucket_arn}/${a}/b/*"] },
  ]
}

module "api_function" {
  source               = "../function"
  permissions_boundary = var.permissions_boundary_arn
  region_guard         = !var.emulator
  name                 = "${local.name}-api"
  package_path         = local.app_zip
  handler              = "app.api.handler"
  memory_mb            = 1024
  timeout_seconds      = 29 # API Gateway's integration limit
  reserved_concurrency = local.reserved.api
  vpc                  = local.vpc
  db_user              = "app_rw"
  db_resource_id       = local.db.resource_id
  environment          = local.api_env
  policy_statements = concat(local.object_statements, local.send_statements, [
    { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = [for p in aws_ssm_parameter.app_key : p.arn] },
    # Exactly the admin calls CognitoAuthProvider makes (identity/cognito.py). AdminCreateUser
    # marks the email verified itself, so AdminUpdateUserAttributes isn't needed. Calls made
    # with the user's own token (ChangePassword, the TOTP enrolment calls, RevokeToken)
    # aren't governed by IAM.
    {
      Effect = "Allow"
      Action = [
        "cognito-idp:AdminCreateUser",
        "cognito-idp:AdminGetUser",
        "cognito-idp:AdminSetUserPassword",
        "cognito-idp:AdminInitiateAuth",
        "cognito-idp:AdminRespondToAuthChallenge",
        "cognito-idp:AdminSetUserMFAPreference",
        "cognito-idp:AdminUserGlobalSignOut",
        "cognito-idp:AdminDeleteSoftwareToken",
        "cognito-idp:AdminDeleteUser", # Delete my login (#699 part 4)
      ]
      Resource = [module.auth.user_pool_arn]
    },
  ])
}

module "api" {
  source              = "../api"
  name                = local.name
  cors_origins        = concat(var.web_origins, local.team_origins)
  jwt_issuer          = module.auth.issuer
  jwt_audience        = [module.auth.client_id]
  function_name       = module.api_function.function_name
  function_invoke_arn = module.api_function.invoke_arn
  domain_name         = var.api_domain
  certificate_arn     = var.api_certificate_arn
}

module "cdn" {
  count               = local.cloudfront ? 1 : 0
  source              = "../cdn"
  name                = local.name
  api_origin          = module.api.origin
  aliases             = var.cdn_aliases
  canonical_host      = length(var.cdn_aliases) > 0 ? var.cdn_aliases[0] : ""
  acm_certificate_arn = var.cdn_certificate_arn
  upload_origin       = local.upload_origin
}

# The company's own area (D-187): the same module, its own bucket, distribution and certificate. No upload origin:
# nothing is uploaded from it.
module "team_cdn" {
  count               = local.cloudfront && var.team_domain != "" ? 1 : 0
  source              = "../cdn"
  name                = "${local.name}-team"
  api_origin          = module.api.origin
  aliases             = [var.team_domain]
  canonical_host      = var.team_domain
  acm_certificate_arn = var.team_certificate_arn
  viewer_request      = "team_viewer_request.js"
  internal            = true
}

# Jobs from SQS and the EventBridge schedules (app.worker.handler). Same zip as the API.
module "worker" {
  source               = "../function"
  permissions_boundary = var.permissions_boundary_arn
  region_guard         = !var.emulator
  name                 = "${local.name}-worker"
  package_path         = local.app_zip
  handler              = "app.worker.handler"
  memory_mb            = 1024
  timeout_seconds      = 900
  reserved_concurrency = local.reserved.worker
  vpc                  = local.vpc
  db_user              = "app_rw"
  db_resource_id       = local.db.resource_id
  environment          = local.worker_env
  sqs_trigger          = { arn = module.jobs.arn, batch_size = 1, maximum_concurrency = var.worker_max_concurrency }
  policy_statements    = concat(local.object_statements, local.send_statements, local.worker_render_statements, local.worker_erase_statements, local.worker_bedrock_statements)
}

# Outside the VPC, no database, SES only (HLD §4). The handler comes with SqsMailer.
# The mailer gets APP_ORIGIN for the links and the logo in every email (#676).
module "mailer" {
  source               = "../function"
  permissions_boundary = var.permissions_boundary_arn
  region_guard         = !var.emulator
  name                 = "${local.name}-mailer"
  package_path         = local.app_zip
  handler              = "app.mailer.handler"
  timeout_seconds      = 30
  reserved_concurrency = local.reserved.mailer
  environment          = { PLATFORM_ENV = var.env, MAIL_FROM_DOMAIN = var.mail_domain, OWN_MAILBOXES = var.own_mailboxes ? "1" : "0", APP_ORIGIN = var.web_origins[0] }
  sqs_trigger          = { arn = module.mail.arn, batch_size = 10 }
  # While SES is in the sandbox it also authorizes the call against the verified recipient identity, so the role needs
  # this account's other identities too (#665); that grant is limited to sending as no-reply@<mail domain>.
  policy_statements = concat(
    var.mail_domain == "" ? [] : [
      { Effect = "Allow", Action = ["ses:SendEmail"], Resource = [aws_sesv2_email_identity.mail[0].arn] },
    ],
    var.mail_domain == "" ? [] : [{
      Effect    = "Allow"
      Action    = ["ses:SendEmail"]
      Resource  = ["arn:aws:ses:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:identity/*"]
      Condition = { StringEquals = { "ses:FromAddress" = "no-reply@${var.mail_domain}" } }
    }],
  )
}

# Applies migrations and refdata as the master. Invoked by the deploy step, never by users.
module "migrator" {
  source               = "../function"
  permissions_boundary = var.permissions_boundary_arn
  region_guard         = !var.emulator
  name                 = "${local.name}-migrator"
  package_path         = "${var.packages_dir}/migrator.zip"
  handler              = "migrator.handler.handler"
  timeout_seconds      = 300
  reserved_concurrency = local.reserved.migrator
  vpc                  = local.vpc
  environment = merge(local.db_env, {
    DB_MASTER_USER           = local.db.master_username
    DB_MASTER_PASSWORD_PARAM = local.db.master_password_parameter
    GIT_SHA                  = var.git_sha
  })
  policy_statements = [
    { Effect = "Allow", Action = ["ssm:GetParameter"], Resource = [local.db.master_password_parameter_arn] },
  ]
}

# Migrations run inside the apply, before the API and worker change (HLD §11). The
# invocation runs again whenever the migrator's code or the deployed commit changes, and
# a function error fails the apply, so a saved plan applies in the right order.
resource "aws_lambda_invocation" "migrate" {
  count         = var.emulator ? 0 : 1
  function_name = module.migrator.function_name
  input         = jsonencode(var.skip_refdata ? { skip_refdata = true } : {})
  triggers = {
    code    = module.migrator.source_code_hash
    git_sha = var.git_sha
  }
}

# The retention Lambda (LLD-6 §6.1, L6-5; D-041): same zip as the worker, its own role,
# and the only function that logs in as app_retention, which can execute the retention.*
# functions and nothing else. No S3 rights yet: no rule built so far deletes a file. Left
# unreserved, so TD-6's caps and the prod quota of 156 are unchanged; its two schedules
# never overlap and a second run would find nothing left to delete.
module "retention" {
  source               = "../function"
  permissions_boundary = var.permissions_boundary_arn
  region_guard         = !var.emulator
  name                 = "${local.name}-retention"
  package_path         = local.app_zip
  handler              = "app.retention.handler"
  timeout_seconds      = 900 # the handler stops itself after 10 minutes (BUDGET_SECONDS)
  vpc                  = local.vpc
  db_user              = "app_retention"
  db_resource_id       = local.db.resource_id
  environment          = merge(local.db_env, local.after_migrations)
}

# The PDF renderer (TD-9; TD-1(b) amendment, D-042): WeasyPrint with its own native
# libraries and fonts, from its own zip (scripts/build_renderer.py), so none of that is in
# the API's or the worker's package or cold start. 1024 MB: about 0.3 s warm and 1.3 s
# cold for a one-page invoice in the local measurements, to be re-measured on arm64 on the
# first staging deploy (the self-test task). Outside the VPC, with no database login.
#
# The worker reaches it through the `render` queue (EM decision on #79): the worker
# already sends to SQS through the VPC's SQS endpoint, so this needs no Lambda endpoint
# (about USD 7-8 a month per AZ) and gets SQS's retries and a DLQ. A message carries an
# S3 key under render-input/b/*, never the document body (EM, D-042). The worker may put
# inputs there and send to this queue; the renderer may read them (the lifecycle rule
# expires them; nothing deletes them), write PDFs
# under documents/b/*, and use our key only through S3. Unreserved, so TD-6's caps and the
# quota of 156 are unchanged; the trigger caps it at render_max_concurrency.
locals {
  # The renderer writes failed.json on this try, the one that sends the message to the DLQ.
  render_max_receives = 5
}

module "render" {
  source                     = "../queue"
  name                       = "${local.name}-render"
  visibility_timeout_seconds = 360 # AWS's guidance for a Lambda trigger: 6 x the function's timeout
  max_receive_count          = local.render_max_receives
}

module "renderer" {
  source               = "../function"
  permissions_boundary = var.permissions_boundary_arn
  region_guard         = !var.emulator
  name                 = "${local.name}-renderer"
  package_path         = "${var.packages_dir}/renderer.zip"
  handler              = "renderer.handler.handler"
  memory_mb            = 1024
  timeout_seconds      = 60 # a 1000-line invoice took 12 s locally at this size
  # At most 5 renders at once, so a burst of finalized invoices waits in the queue rather
  # than taking concurrency from the API (2 is the lowest SQS allows).
  sqs_trigger = { arn = module.render.arn, batch_size = 1, maximum_concurrency = var.render_max_concurrency }
  environment = { OBJECTS_BUCKET = module.storage.bucket, RENDER_MAX_RECEIVES = tostring(local.render_max_receives) }
  # D-042: read render inputs (never delete them: the lifecycle rule does), write PDFs
  # (and failed.json on the last try) under documents/, and use our key only through
  # S3. Nothing else in the bucket, no list, no other service.
  policy_statements = [
    { Effect = "Allow", Action = ["s3:GetObject"], Resource = ["${module.storage.bucket_arn}/render-input/b/*"] },
    { Effect = "Allow", Action = ["s3:PutObject"], Resource = ["${module.storage.bucket_arn}/documents/b/*"] },
    {
      Effect    = "Allow"
      Action    = ["kms:Decrypt", "kms:GenerateDataKey"]
      Resource  = [module.storage.kms_key_arn]
      Condition = { StringEquals = { "kms:ViaService" = "s3.${data.aws_region.current.region}.amazonaws.com" } }
    },
  ]
}

# Schedules (TD-25, HLD §4, LLD-6 §6.1). The purge and retention rules stay DISABLED until
# Pankaj's staging decision and a dry run there; every rule also ships disabled in
# refdata (retention.<rule>.enabled), so enabling a schedule alone deletes nothing.
locals {
  schedule_targets = {
    worker    = { arn = module.worker.function_arn, name = module.worker.function_name }
    retention = { arn = module.retention.function_arn, name = module.retention.function_name }
  }
  schedules = {
    sweep-outbox = { expression = "rate(1 minute)", target = "worker", task = "sweep_outbox", enabled = true }
    purge        = { expression = "rate(1 hour)", target = "retention", task = "purge_operational", enabled = false }
    retention    = { expression = "cron(0 21 * * ? *)", target = "retention", task = "retention", enabled = false } # 02:30 IST
    # Due-date reminder emails (#616, D-143): on from #715 (Pankaj 2026-12-14), in the same change as the refdata row
    # filing.due_reminders.enabled = "true" dated 2026-12-15. Refdata "false" stops the task at once.
    due-reminders = { expression = "cron(30 3 * * ? *)", target = "worker", task = "due_reminders", enabled = true } # 09:00 IST
    # Closed businesses (#699 part 3): the 7-day reminder and the day-30 erase. On from #715, in the same change as
    # refdata account.closure.enabled = "true", so a closing is always erased on day 30.
    account-closures = { expression = "cron(30 4 * * ? *)", target = "worker", task = "account_closures", enabled = true } # 10:00 IST
    # Uploaded files go after the annual return (#706): on, as Pankaj asked on 2026-12-14 ("keep the deletion of
    # uploaded files switched on"). The task does nothing while refdata filing.gstr9.enabled is false, because no
    # annual return can be recorded then; refdata annual.uploads.delete.enabled = "false" stops it at once.
    # It deletes with the worker's delete right on its own areas (worker_erase_statements, #699 part 3).
    annual-file-cleanup = { expression = "cron(0 4 * * ? *)", target = "worker", task = "annual_file_cleanup", enabled = true } # 09:30 IST
  }
}

resource "aws_cloudwatch_event_rule" "schedule" {
  for_each            = local.schedules
  name                = "${local.name}-${each.key}"
  schedule_expression = each.value.expression
  state               = each.value.enabled ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "schedule" {
  for_each = local.schedules
  rule     = aws_cloudwatch_event_rule.schedule[each.key].name
  arn      = local.schedule_targets[each.value.target].arn
  input    = jsonencode({ task = each.value.task })
}

resource "aws_lambda_permission" "schedule" {
  for_each      = local.schedules
  statement_id  = "AllowEventBridge-${each.key}"
  action        = "lambda:InvokeFunction"
  function_name = local.schedule_targets[each.value.target].name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.schedule[each.key].arn
}

# Alarms (TD-24): a message in a DLQ is a job, an email or a render that failed five times.
resource "aws_sns_topic" "alarms" {
  name = "${local.name}-alarms"
}

resource "aws_sns_topic_subscription" "alarms" {
  for_each  = toset(var.budget_alert_emails)
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = each.value
}

resource "aws_cloudwatch_metric_alarm" "dlq" {
  for_each            = { jobs = module.jobs.dlq_name, mail = module.mail.dlq_name, render = module.render.dlq_name }
  alarm_name          = "${local.name}-${each.key}-dlq"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = each.value }
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

# A failed retention run: the log line names the rule and the exception class only.
resource "aws_cloudwatch_metric_alarm" "retention_errors" {
  alarm_name          = "${local.name}-retention-errors"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = module.retention.function_name }
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

# Launch alarms (D-131): a function that crashed, the API answering 5xx, and a busy database. Each is a
# standard CloudWatch alarm, about USD 0.10 a month (list price, not checked against a bill).
resource "aws_cloudwatch_metric_alarm" "function_errors" {
  for_each = {
    api      = module.api_function.function_name
    worker   = module.worker.function_name
    renderer = module.renderer.function_name
  }
  alarm_name          = "${local.name}-${each.key}-errors"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = each.value }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

# More than five 5xx answers in five minutes, twice running: the app or the database is failing, not one
# unlucky request.
resource "aws_cloudwatch_metric_alarm" "api_5xx" {
  alarm_name          = "${local.name}-api-5xx"
  namespace           = "AWS/ApiGateway"
  metric_name         = "5xx"
  dimensions          = { ApiId = module.api.api_id, Stage = "$default" }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 2
  threshold           = 5
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

# Item 32 (#755): the API is slow, not broken. API Gateway's Latency (the whole answer time, Lambda included) at the 95th
# percentile over 3 seconds in 3 of 5 five-minute periods. One slow request never trips it; a quiet hour (no data) is
# fine, not slow. About USD 0.10 a month like the others (CEO agreed 2026-12-25).
resource "aws_cloudwatch_metric_alarm" "api_p95_latency" {
  alarm_name          = "${local.name}-api-p95-latency"
  alarm_description   = "API p95 answer time over ${var.api_p95_alarm_ms} ms in 3 of 5 five-minute periods (#755)."
  namespace           = "AWS/ApiGateway"
  metric_name         = "Latency"
  dimensions          = { ApiId = module.api.api_id, Stage = "$default" }
  extended_statistic  = "p95"
  period              = 300
  evaluation_periods  = 5
  datapoints_to_alarm = 3
  threshold           = var.api_p95_alarm_ms
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_cloudwatch_metric_alarm" "db_cpu" {
  count               = var.emulator ? 0 : 1
  alarm_name          = "${local.name}-db-cpu"
  namespace           = "AWS/RDS"
  metric_name         = "CPUUtilization"
  dimensions          = { DBInstanceIdentifier = module.database[0].identifier }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = [aws_sns_topic.alarms.arn]
}

resource "aws_budgets_budget" "monthly" {
  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = var.budget_alert_emails
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = var.budget_alert_emails
  }
}

output "app_url" { value = local.cloudfront && length(var.cdn_aliases) == 0 ? "https://${module.cdn[0].domain_name}" : var.web_origins[0] }
output "api_endpoint" { value = module.api.endpoint }
output "api_origin" { value = module.api.origin }
# Point api_domain at this name in DNS (empty until api_domain is set).
output "api_regional_domain_name" { value = module.api.regional_domain_name }
output "user_pool_id" { value = module.auth.user_pool_id }
output "user_pool_client_id" { value = module.auth.client_id }
output "migrator_function" { value = module.migrator.function_name }
output "renderer_function" { value = module.renderer.function_name }
output "objects_bucket" { value = module.storage.bucket }
output "upload_origin" { value = local.upload_origin }
output "web_bucket" { value = local.cloudfront ? module.cdn[0].web_bucket : "" }
output "team_web_bucket" { value = one(module.team_cdn[*].web_bucket) }
output "team_distribution_id" { value = one(module.team_cdn[*].distribution_id) }
output "team_noindex" { value = one(module.team_cdn[*].robots_header) }
output "team_target" {
  description = "Where the company area's name points: its CloudFront distribution."
  value       = one([for c in module.team_cdn : { domain_name = c.domain_name, zone_id = c.hosted_zone_id }])
}
output "cdn_distribution_id" { value = local.cloudfront ? module.cdn[0].distribution_id : "" }
# For the DNS records (infra/modules/domain).
output "cdn_target" {
  value = local.cloudfront ? { domain_name = module.cdn[0].domain_name, zone_id = module.cdn[0].hosted_zone_id } : null
}
output "api_target" {
  value = var.api_domain == "" ? null : { domain_name = module.api.regional_domain_name, zone_id = module.api.regional_zone_id }
}
# The identity's id (its name), which is only known once it exists, so the DNS module reads its DKIM tokens
# after it is made (on the first apply), not before.
output "mail_identity" { value = var.mail_domain == "" ? "" : aws_sesv2_email_identity.mail[0].id }
output "migrate_input" { value = one(aws_lambda_invocation.migrate[*].input) }
output "api_p95_latency_alarm" { value = aws_cloudwatch_metric_alarm.api_p95_latency }
output "db_statement_timeouts" {
  value = { for k, f in { api = module.api_function, worker = module.worker, retention = module.retention } : k => f.statement_timeout_ms }
}
output "worker_max_concurrency" { value = module.worker.max_concurrency }
output "log_formats" {
  value = [for f in [module.api_function, module.worker, module.mailer, module.migrator, module.retention, module.renderer] : f.log_format]
}
