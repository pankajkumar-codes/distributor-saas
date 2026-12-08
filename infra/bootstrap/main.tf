# Run once per AWS account with local state, before the environments (docs/RUNBOOK.md, "First deploy").
# Creates the private, versioned bucket that holds Terraform state, and the role GitHub Actions signs in as
# to deploy (OIDC: no stored AWS keys anywhere).

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"
    }
  }
}

provider "aws" {
  region = "ap-south-1"
}

variable "github_repository" {
  description = "owner/name of the repository whose deploy workflow may assume the deploy role"
  type        = string
  default     = "pankajkumar-codes/distributor-saas"
}
variable "domain" {
  description = "The product's domain (D-148). Its Route 53 hosted zone is made here, once, so its name servers can be set at the registrar (Spaceship) before the first deploy; infra/envs/prod finds the zone by this name."
  type        = string
  default     = "kartaa.co.in"
}
variable "deploy_environments" {
  description = "GitHub environments (Settings > Environments) whose jobs may assume the deploy role. Each must have required reviewers and deployment branches limited to main."
  type        = list(string)
  default     = ["prod"]
}

data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "state" {
  bucket = "distsaas-tfstate-${data.aws_caller_identity.current.account_id}"
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Saved plans from .github/workflows/deploy.yml hold state, secrets included.
# The apply job deletes its plan; this removes any whose apply never ran.
resource "aws_s3_bucket_lifecycle_configuration" "state" {
  bucket     = aws_s3_bucket.state.id
  depends_on = [aws_s3_bucket_versioning.state]
  rule {
    id     = "saved-plans"
    status = "Enabled"
    filter {
      prefix = "plans/"
    }
    expiration {
      days = 7
    }
    noncurrent_version_expiration {
      noncurrent_days = 1
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "state_bucket" { value = aws_s3_bucket.state.bucket }

# GitHub Actions as an identity provider. AWS no longer checks these thumbprints for GitHub's issuer, but
# the provider field is still asked for by older AWS provider versions.
resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1", "1c58a3a8518e8759bf075b76b750d4f2df264fcd"]
}

# Only a job of this repository running in one of the listed GitHub environments can assume it, exactly
# (no wildcard on the subject), so a pull request or another branch never gets AWS credentials.
resource "aws_iam_role" "deploy" {
  name                 = "distsaas-github-deploy"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
          "token.actions.githubusercontent.com:sub" = [for e in var.deploy_environments : "repo:${var.github_repository}:environment:${e}"]
        }
      }
    }]
  })
}

# Terraform creates IAM roles, VPC endpoints, RDS and the rest of infra/modules, so the role is broad. A
# least-privilege policy is a follow-up (docs/DEPLOYMENT.md). The deny below keeps it to India (D-094):
# outside Mumbai and Hyderabad it may only call the global services (IAM, STS, budgets, Route 53, and
# CloudFront with the us-east-1 certificate CloudFront needs for the site, D-148). None of them hold tenant data.
resource "aws_iam_role_policy_attachment" "deploy_admin" {
  role       = aws_iam_role.deploy.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

resource "aws_iam_role_policy" "deploy_india_only" {
  name = "india-only"
  role = aws_iam_role.deploy.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "IndiaOnly"
      Effect    = "Deny"
      NotAction = ["iam:*", "sts:*", "budgets:*", "cloudfront:*", "acm:*", "route53:*", "support:*", "health:*", "ce:*"]
      Resource  = "*"
      Condition = { StringNotEquals = { "aws:RequestedRegion" = ["ap-south-1", "ap-south-2"] } }
    }]
  })
}

output "deploy_role_arn" { value = aws_iam_role.deploy.arn }

# DNS for the domain (D-148). The registrar stays Spaceship; after this apply, set the four name_servers there
# (docs/RUNBOOK.md, "First deploy"). Deleting the zone would change its name servers and take the site and email
# off the internet, so it is protected. About USD 0.50 a month.
resource "aws_route53_zone" "domain" {
  name    = var.domain
  comment = "Kartaa: site, API and mail records (infra/envs/prod)"
  lifecycle {
    prevent_destroy = true
  }
}

output "name_servers" {
  description = "Set these four at the registrar (Spaceship > the domain > Nameservers > Custom)."
  value       = aws_route53_zone.domain.name_servers
}
