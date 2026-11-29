terraform {
  required_version = ">= 1.10"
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

variable "web_origins" { type = list(string) }
variable "api_domain" {
  type    = string
  default = ""
}
variable "api_certificate_arn" {
  type    = string
  default = ""
}
variable "budget_alert_emails" { type = list(string) }
variable "git_sha" {
  type    = string
  default = "unknown"
}
variable "reserve_concurrency" {
  description = "Reserve TD-6's per-function caps. Needs an account Lambda concurrency quota of at least 156 in ap-south-1 (P-4); false deploys without reserving, for a small test launch while the quota request is pending."
  type        = bool
  default     = true
}
variable "web_host" {
  description = "cloudflare_pages (D-131: the web files and landing page on Cloudflare Pages, deployed by .github/workflows/deploy.yml) or cloudfront (the AWS fallback)."
  type        = string
  default     = "cloudflare_pages"
  validation {
    condition     = contains(["cloudfront", "cloudflare_pages"], var.web_host)
    error_message = "web_host must be cloudfront or cloudflare_pages."
  }
}
variable "mail_domain" {
  type    = string
  default = ""
}

module "stack" {
  source              = "../../modules/stack"
  env                 = "prod"
  web_origins         = var.web_origins
  api_domain          = var.api_domain
  api_certificate_arn = var.api_certificate_arn
  packages_dir        = "${path.root}/../../../build"
  git_sha             = var.git_sha
  mail_domain         = var.mail_domain
  web_host            = var.web_host
  db_instance_class   = "db.t4g.micro"
  db_multi_az         = false # switch on before live invoices
  deletion_protection = true
  # TD-6. Needs an account Lambda concurrency quota of at least 156 (these 56 plus the
  # 100 Lambda keeps unreserved); request the increase before the first prod apply.
  reserved_concurrency = var.reserve_concurrency ? { api = 40, worker = 10, mailer = 5, migrator = 1 } : null
  monthly_budget_usd   = 60 # TD-21
  budget_alert_emails  = var.budget_alert_emails
}

output "api_endpoint" { value = module.stack.api_endpoint }
output "api_origin" { value = module.stack.api_origin }
output "api_regional_domain_name" { value = module.stack.api_regional_domain_name }
output "user_pool_id" { value = module.stack.user_pool_id }
output "user_pool_client_id" { value = module.stack.user_pool_client_id }
output "migrator_function" { value = module.stack.migrator_function }
output "app_url" { value = module.stack.app_url }
output "web_bucket" { value = module.stack.web_bucket }
output "cdn_distribution_id" { value = module.stack.cdn_distribution_id }
output "upload_origin" { value = module.stack.upload_origin }
