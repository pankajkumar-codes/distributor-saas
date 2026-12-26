terraform {
  required_version = ">= 1.17"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # State lives in the bucket created by infra/bootstrap. Fill in the bucket name
  # after bootstrapping, then run: terraform init
  backend "s3" {
    key          = "prod/terraform.tfstate"
    region       = "ap-south-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = "ap-south-1" # Mumbai

  default_tags {
    tags = {
      Project     = "distributor-saas"
      Environment = "prod"
      ManagedBy   = "terraform"
    }
  }
}

# Only for the site's certificate: CloudFront accepts certificates from us-east-1 alone (D-148). Nothing else,
# and no data, is created there.
provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"

  default_tags {
    tags = {
      Project     = "distributor-saas"
      Environment = "prod"
      ManagedBy   = "terraform"
    }
  }
}

variable "domain" {
  description = "The product's domain (D-148). The site (landing page and app) is https://www.<domain>, <domain> redirects there (#745), and the API is https://api.<domain>. Its Route 53 hosted zone comes from infra/bootstrap."
  type        = string
  default     = "kartaa.co.in"
  validation {
    condition     = can(regex("^[a-z0-9-]+(\\.[a-z0-9-]+)+$", var.domain))
    error_message = "domain must be a bare lower-case name such as kartaa.co.in."
  }
}
variable "budget_alert_emails" { type = list(string) }
variable "git_sha" {
  type    = string
  default = "unknown"
}
variable "skip_refdata" {
  description = "Set by the deploy workflow on a rollback only (#756): leave the loaded refdata as it is."
  type        = bool
  default     = false
}
variable "db_backup_retention_days" {
  description = "Days of automated database backups. TD-22 wants 35 (RDS's maximum); 1 only while the AWS account is on the Free plan, which refuses more (#653, Pankaj 2026-12-08). Back to 35 when the account moves to a paid plan (P-5, before 2027-01-25)."
  type        = number
  default     = 35
  validation {
    condition     = var.db_backup_retention_days >= 1 && var.db_backup_retention_days <= 35
    error_message = "Between 1 and 35 days: 0 would switch database backups off."
  }
}

variable "reserve_concurrency" {
  description = "Reserve TD-6's per-function caps. Needs an account Lambda concurrency quota of at least 156 in ap-south-1 (P-4); false deploys without reserving, for a small test launch while the quota request is pending."
  type        = bool
  default     = true
}

# Certificates and DNS records for the domain (D-148). The certificates are inputs to the stack, the records point
# at what the stack makes; Terraform orders the two.
module "domain" {
  source      = "../../modules/domain"
  providers   = { aws = aws, aws.us_east_1 = aws.us_east_1 }
  domain      = var.domain
  site_target = module.stack.cdn_target
  team_target = module.stack.team_target
  api_target  = module.stack.api_target
  mail        = { identity = module.stack.mail_identity, region = "ap-south-1" }
  # Our own mailboxes (support@, admin@) are at Zoho Mail, India data centre. Values from its DNS Mapping page, 2026-12-26.
  root_mx = ["10 mx.zoho.in", "20 mx2.zoho.in", "50 mx3.zoho.in"]
  root_txt = [
    "zoho-verification=zb90778782.zmverify.zoho.in", # Zoho checks that we own the domain
    "v=spf1 include:zohomail.in ~all",               # Zoho may send as @kartaa.co.in; SES's SPF is on mail.kartaa.co.in
  ]
  mailbox_dkim = { zmail = "v=DKIM1; k=rsa; p=MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCzLQ31VUUa0yPIGpjpaHf2gidEAxsskGJ+g4jn4nz3o+Rcm1jr7RzB9L+mp3N4BS8EMx9cg7vyOJpDULYlUj0/m+CDzBPPY7AHf/ge1RFd3Rf5WmJyLJ1IH4B0FlIPxToSh8TfuRvkr0u0MGzXqY2ERG+FGKbxhtNkyjTcg20kOQIDAQAB" } # a public key
}

# Made by infra/bootstrap (#574): every function role carries it, and the deploy role can create no role without it.
data "aws_caller_identity" "current" {}

module "stack" {
  source                   = "../../modules/stack"
  env                      = "prod"
  permissions_boundary_arn = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/distsaas-function-boundary"
  web_origins              = ["https://www.${var.domain}"]
  cdn_aliases              = module.domain.site_aliases
  cdn_certificate_arn      = module.domain.site_certificate_arn
  team_domain              = module.domain.team_name
  team_certificate_arn     = module.domain.team_certificate_arn
  api_domain               = module.domain.api_name
  api_certificate_arn      = module.domain.api_certificate_arn
  packages_dir             = "${path.root}/../../../build"
  git_sha                  = var.git_sha
  # SES sends from no-reply@<domain>; it stays in the SES sandbox (verified addresses only) until production access.
  mail_domain              = var.domain
  own_mailboxes            = false # true in the change that adds the mail provider's MX records (RUNBOOK, First deploy step 10)
  db_instance_class        = "db.t4g.micro"
  db_multi_az              = false # switch on before live invoices
  db_backup_retention_days = var.db_backup_retention_days
  skip_refdata             = var.skip_refdata
  deletion_protection      = true
  # TD-6. Needs an account Lambda concurrency quota of at least 156 (these 56 plus the
  # 100 Lambda keeps unreserved); request the increase before the first prod apply.
  reserved_concurrency = var.reserve_concurrency ? { api = 40, worker = 10, mailer = 5, migrator = 1 } : null
  monthly_budget_usd   = 60 # TD-21
  budget_alert_emails  = var.budget_alert_emails
  # The AI bill reader (#595, D-134; on from #715): Claude Haiku 4.5 through the India in-country profile, which keeps
  # every request in Mumbai or Hyderabad. Pankaj enables the model in the Bedrock console (Mumbai) before deploying.
  bill_reader_profile = "in.anthropic.claude-haiku-4-5-20251001-v1:0"
}

output "api_endpoint" { value = module.stack.api_endpoint }
output "api_origin" { value = module.stack.api_origin }
output "user_pool_id" { value = module.stack.user_pool_id }
output "user_pool_client_id" { value = module.stack.user_pool_client_id }
output "migrator_function" { value = module.stack.migrator_function }
output "app_url" { value = module.stack.app_url }
output "web_bucket" { value = module.stack.web_bucket }
output "cdn_distribution_id" { value = module.stack.cdn_distribution_id }
output "team_web_bucket" { value = module.stack.team_web_bucket }
output "team_distribution_id" { value = module.stack.team_distribution_id }
output "team_noindex" { value = module.stack.team_noindex }
output "upload_origin" { value = module.stack.upload_origin }
output "mail_from_domain" { value = module.domain.mail_from_domain }
