# One Lambda function: its role, its logs, and optionally its VPC placement, its IAM
# database user and an SQS trigger. The API's routes live in the api module.

variable "name" {
  description = "Function name, e.g. distsaas-staging-api"
  type        = string
}
variable "package_path" {
  description = "Zip built by scripts/build_lambda.sh"
  type        = string
}
variable "handler" { type = string }
variable "memory_mb" {
  type    = number
  default = 512
}
variable "timeout_seconds" {
  type    = number
  default = 15
}
variable "reserved_concurrency" {
  description = "TD-6 connection caps. -1 leaves the function unreserved (see the env's note on account quotas)."
  type        = number
  default     = -1
}
variable "vpc" {
  description = "Subnets and security groups, or null to run outside the VPC (the mailer)."
  type = object({
    subnet_ids         = list(string)
    security_group_ids = list(string)
  })
  default = null
}
variable "environment" {
  type    = map(string)
  default = {}
}
variable "db_user" {
  description = "Database login this function connects as with an IAM token, or empty for none."
  type        = string
  default     = ""
}
variable "db_resource_id" {
  type    = string
  default = ""
}
variable "permissions_boundary" {
  description = "ARN of the IAM policy that caps this function's role (#574, made by infra/bootstrap), or null for none (the emulator)."
  type        = string
  default     = null
}
variable "policy_statements" {
  description = "IAM statements as objects; `any` because statements with and without a Condition differ in type."
  type        = any
  default     = []
}
variable "sqs_trigger" {
  description = "Queue to consume, with ReportBatchItemFailures, or null. maximum_concurrency caps the concurrent invocations this queue starts (2 to 1000); null leaves it uncapped."
  type = object({
    arn                 = string
    batch_size          = number
    maximum_concurrency = optional(number)
  })
  default = null
  validation {
    condition     = try(var.sqs_trigger.maximum_concurrency, null) == null || try(var.sqs_trigger.maximum_concurrency >= 2 && var.sqs_trigger.maximum_concurrency <= 1000, false)
    error_message = "sqs_trigger.maximum_concurrency must be between 2 and 1000 (an SQS event source limit)."
  }
}
variable "region_guard" {
  description = "Attach the india-only Deny below. Off only on the local emulator, whose Lambda checks a VPC function's role without the region in the request context, so the Deny refuses CreateFunction there (docs/AWS_EMULATOR.md)."
  type        = bool
  default     = true
}
variable "log_retention_days" {
  description = "Days this function's log group is kept. One year by default (D-155, #697): CERT-In asks for 180 days of logs and the DPDP Rules for one year, so anything under 180 is refused."
  type        = number
  default     = 365
  validation {
    condition     = var.log_retention_days >= 180
    error_message = "Keep logs for at least 180 days (CERT-In directions of 28 April 2022); 365 is the default (D-155)."
  }
}

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  db_statements = var.db_user == "" ? [] : [{
    Effect   = "Allow"
    Action   = ["rds-db:connect"]
    Resource = ["arn:aws:rds-db:${data.aws_region.current.region}:${data.aws_caller_identity.current.account_id}:dbuser:${var.db_resource_id}/${var.db_user}"]
  }]
  sqs_statements = var.sqs_trigger == null ? [] : [{
    Effect   = "Allow"
    Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:ChangeMessageVisibility"]
    Resource = [var.sqs_trigger.arn]
  }]
  statements = concat(local.db_statements, local.sqs_statements, var.policy_statements)
}

resource "aws_iam_role" "this" {
  name                 = var.name
  permissions_boundary = var.permissions_boundary
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# Logs only; the VPC policy adds the network-interface rights a VPC function needs.
resource "aws_iam_role_policy_attachment" "base" {
  role       = aws_iam_role.this.name
  policy_arn = var.vpc == null ? "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole" : "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_iam_role_policy" "this" {
  count  = length(local.statements) > 0 ? 1 : 0
  name   = "function"
  role   = aws_iam_role.this.id
  policy = jsonencode({ Version = "2012-10-17", Statement = local.statements })
}

# Tenant data stays in India (D-094): whatever else is granted, this function's role is refused any call made in
# a region other than Mumbai and Hyderabad. Services that have no region of their own (IAM, STS, CloudFront,
# Route 53 and the account-level ones) are exempt, as AWS requires. A drift guard: the Allow statements above
# already name this stack's own resources, so this changes nothing today.
resource "aws_iam_role_policy" "india_only" {
  count = var.region_guard ? 1 : 0
  name  = "india-only"
  role  = aws_iam_role.this.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "DenyOutsideIndia"
      Effect = "Deny"
      NotAction = [
        "iam:*", "sts:*", "cloudfront:*", "route53:*", "route53domains:*", "support:*", "budgets:*",
        "ce:*", "cur:*", "health:*", "trustedadvisor:*", "globalaccelerator:*", "waf:*", "organizations:*",
      ]
      Resource = "*"
      Condition = {
        StringNotEquals = { "aws:RequestedRegion" = ["ap-south-1", "ap-south-2"] }
      }
    }]
  })
}

moved {
  from = aws_iam_role_policy.india_only
  to   = aws_iam_role_policy.india_only[0]
}

resource "aws_cloudwatch_log_group" "this" {
  name              = "/aws/lambda/${var.name}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "this" {
  function_name                  = var.name
  role                           = aws_iam_role.this.arn
  runtime                        = "python3.12"
  architectures                  = ["arm64"]
  handler                        = var.handler
  filename                       = var.package_path
  source_code_hash               = try(filebase64sha256(var.package_path), null)
  memory_size                    = var.memory_mb
  timeout                        = var.timeout_seconds
  reserved_concurrent_executions = var.reserved_concurrency

  dynamic "vpc_config" {
    for_each = var.vpc == null ? [] : [var.vpc]
    content {
      subnet_ids         = vpc_config.value.subnet_ids
      security_group_ids = vpc_config.value.security_group_ids
    }
  }

  # Item 29 (#753): a function that uses the database stops any one statement 4 seconds before its own timeout, so a
  # stuck query ends with an error and frees the database instead of running on after Lambda has given up. The API
  # (29 s) gets 25 s, under API Gateway's limit. platform_common.db reads it.
  environment {
    variables = merge(
      var.db_user == "" ? {} : { DB_USER = var.db_user, DB_STATEMENT_TIMEOUT_MS = tostring((var.timeout_seconds - 4) * 1000) },
      var.environment,
    )
  }

  # Item 27 (#754): every log line as JSON (time, level, message, logger, request id), so Logs Insights can filter by
  # level or request. Same log volume, no extra cost. logsafe.py still scrubs each record before it is written.
  logging_config {
    log_format            = "JSON"
    log_group             = aws_cloudwatch_log_group.this.name
    application_log_level = "INFO"
    system_log_level      = "INFO" # keeps Lambda's own REPORT lines (duration, memory); WARN would drop them
  }

  depends_on = [aws_cloudwatch_log_group.this, aws_iam_role_policy_attachment.base]
}

resource "aws_lambda_event_source_mapping" "sqs" {
  count                   = var.sqs_trigger == null ? 0 : 1
  event_source_arn        = var.sqs_trigger.arn
  function_name           = aws_lambda_function.this.arn
  batch_size              = var.sqs_trigger.batch_size
  function_response_types = ["ReportBatchItemFailures"]

  dynamic "scaling_config" {
    for_each = var.sqs_trigger.maximum_concurrency == null ? [] : [var.sqs_trigger.maximum_concurrency]
    content {
      maximum_concurrency = scaling_config.value
    }
  }
}

output "function_name" { value = aws_lambda_function.this.function_name }
output "function_arn" { value = aws_lambda_function.this.arn }
output "invoke_arn" { value = aws_lambda_function.this.invoke_arn }
output "source_code_hash" { value = aws_lambda_function.this.source_code_hash }
output "role_name" { value = aws_iam_role.this.name }
output "statement_timeout_ms" { value = lookup(aws_lambda_function.this.environment[0].variables, "DB_STATEMENT_TIMEOUT_MS", "") }
output "max_concurrency" { value = try(var.sqs_trigger.maximum_concurrency, null) }
output "log_format" { value = aws_lambda_function.this.logging_config[0].log_format }
