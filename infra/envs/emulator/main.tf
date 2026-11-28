# Practice apply against the AWS emulator on this computer (D-075, docs/AWS_EMULATOR.md).
# Never real AWS: every service endpoint is the local emulator, the credentials are the
# dummy pair "test"/"test", the endpoint must be on this computer, and the state stays in
# this folder (git-ignored). The stack runs with emulator = true: no RDS (the emulator's
# is SQLite, not PostgreSQL), no CloudFront, and the migrator is not invoked (the
# emulator runs Lambda code in its own Python, which cannot load our compiled libraries).
#
#   ./demo.sh emulator                      # start the emulator, usage reporting off
#   python3 scripts/emulator_packages.py    # placeholder zips (the emulator caps a request at 16 MB)
#   terraform -chdir=infra/envs/emulator init
#   terraform -chdir=infra/envs/emulator apply -var ca_bundle=<emulator certificate>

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
}

variable "endpoint" {
  description = "The emulator's endpoint. Only this computer is accepted."
  type        = string
  default     = "https://127.0.0.1:9297"
  validation {
    condition     = can(regex("^https?://(127\\.0\\.0\\.1|localhost|\\[::1\\])(:[0-9]+)?/?$", var.endpoint))
    error_message = "The endpoint must be the emulator on this computer (127.0.0.1, localhost or [::1]). Real AWS is never a target here."
  }
}

variable "ca_bundle" {
  description = "The emulator's self-signed certificate (PEM). Empty uses the system store."
  type        = string
  default     = ""
}

variable "packages_dir" {
  description = "Folder with app.zip, migrator.zip and renderer.zip. Empty means build/emulator-packages, the small placeholders scripts/emulator_packages.py writes: the emulator refuses a request body over 16 MB and cannot run our code anyway."
  type        = string
  default     = ""
}

provider "aws" {
  region     = "ap-south-1" # Mumbai, as staging and prod (D-094)
  access_key = "test"
  secret_key = "test"

  skip_credentials_validation = true
  skip_metadata_api_check     = true
  s3_use_path_style           = true
  custom_ca_bundle            = var.ca_bundle == "" ? null : var.ca_bundle

  # Every service the stack touches. A service missing here would go to real AWS with
  # the dummy keys and be refused, so add it here when the stack starts using one.
  endpoints {
    apigatewayv2   = var.endpoint
    budgets        = var.endpoint
    cloudfront     = var.endpoint
    cloudwatch     = var.endpoint
    cognitoidp     = var.endpoint
    ec2            = var.endpoint
    events         = var.endpoint
    iam            = var.endpoint
    kms            = var.endpoint
    lambda         = var.endpoint
    logs           = var.endpoint
    rds            = var.endpoint
    s3             = var.endpoint
    secretsmanager = var.endpoint
    sesv2          = var.endpoint
    sns            = var.endpoint
    sqs            = var.endpoint
    ssm            = var.endpoint
    sts            = var.endpoint
  }

  default_tags {
    tags = {
      Project     = "distributor-saas"
      Environment = "emulator"
      ManagedBy   = "terraform"
    }
  }
}

module "stack" {
  source                    = "../../modules/stack"
  env                       = "emulator"
  emulator                  = true
  web_origins               = ["http://localhost:8080"]
  packages_dir              = var.packages_dir == "" ? "${path.root}/../../../build/emulator-packages" : var.packages_dir
  git_sha                   = "emulator"
  deletion_protection       = false
  allow_test_password_login = true
  reserved_concurrency      = null
  monthly_budget_usd        = 50
  budget_alert_emails       = ["alerts@example.test"]
}

output "api_endpoint" { value = module.stack.api_endpoint }
output "user_pool_id" { value = module.stack.user_pool_id }
output "user_pool_client_id" { value = module.stack.user_pool_client_id }
output "objects_bucket" { value = module.stack.objects_bucket }
output "migrator_function" { value = module.stack.migrator_function }
output "renderer_function" { value = module.stack.renderer_function }
