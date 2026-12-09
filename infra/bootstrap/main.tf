# Run once per AWS account with local state, before the environments (docs/RUNBOOK.md, "First deploy").
# Creates the private, versioned bucket that holds Terraform state, and the role GitHub Actions signs in as
# to deploy (OIDC: no stored AWS keys anywhere).

terraform {
  required_version = ">= 1.17"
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
# GitHub's numeric ids for that owner and repository. Repositories created after 15 July 2026 (this one was created
# on 12 October 2026) get OIDC tokens whose subject carries these ids: repo:OWNER@OWNER_ID/REPO@REPO_ID:...
# The ids never change on a rename or transfer. Read them with: gh api repos/<owner>/<name> --jq '[.owner.id, .id]'
variable "github_repository_ids" {
  description = "Numeric GitHub ids of github_repository's owner and of the repository itself, for the OIDC subject"
  type        = object({ owner = number, repository = number })
  default     = { owner = 13355077, repository = 1415858118 }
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
# GitHub sends this repository's subject in its id form (repo:owner@id/name@id:environment:prod); the name-only
# form is kept beside it so the role still works if GitHub ever sends that one, as it does for older repositories.
locals {
  repo_owner = split("/", var.github_repository)[0]
  repo_name  = split("/", var.github_repository)[1]
  deploy_subjects = flatten([for e in var.deploy_environments : [
    "repo:${local.repo_owner}@${var.github_repository_ids.owner}/${local.repo_name}@${var.github_repository_ids.repository}:environment:${e}",
    "repo:${var.github_repository}:environment:${e}",
  ]])
}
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
          "token.actions.githubusercontent.com:sub" = local.deploy_subjects
        }
      }
    }]
  })
}

# Least privilege for the deploy role (#574, D-149). It replaces AdministratorAccess with only what
# infra/modules and the deploy workflow use:
# - S3, Lambda, SQS, SNS, SSM, EventBridge rules and budgets limited to this project's own names (distsaas-*);
# - IAM limited to the function roles (distsaas-prod-*, distsaas-staging-*), each of which must carry the
#   function boundary below, so no role the deploy makes can do more than a Kartaa function needs;
# - the network, database, keys, certificates, CDN, DNS, API Gateway, Cognito, SES, logs and alarms by service,
#   because their resource names are made by AWS or their APIs do not take a resource for every call.
# The India-only deny below still applies on top. Nothing here can change the deploy role itself, the boundary,
# or the state bucket's settings. If a deploy stops with AccessDenied for something new, set
# deploy_admin_fallback = true, apply this root again, deploy, then add the missing action here and set it back.
locals {
  account    = data.aws_caller_identity.current.account_id
  role_arns  = ["arn:aws:iam::${local.account}:role/distsaas-prod-*", "arn:aws:iam::${local.account}:role/distsaas-staging-*"]
  boundary   = "arn:aws:iam::${local.account}:policy/distsaas-function-boundary"
  state_arn  = "arn:aws:s3:::${aws_s3_bucket.state.bucket}"
  deploy_arn = "arn:aws:iam::${local.account}:role/distsaas-github-deploy" # aws_iam_role.deploy.arn, known at plan
  mine       = "distsaas-*"
}

variable "deploy_admin_fallback" {
  description = "Temporary escape hatch (#574): true attaches AdministratorAccess again (still India-only). Leave false."
  type        = bool
  default     = false
}

# The most any function role may do, whatever its own policy says (#574). Function roles are made by
# infra/modules/function with this as their permissions boundary; the deploy role cannot change it.
resource "aws_iam_policy" "function_boundary" {
  name        = "distsaas-function-boundary"
  description = "Kartaa: the most a Lambda function role may do (#574)"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "FunctionWork"
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents",
          "ec2:CreateNetworkInterface", "ec2:DescribeNetworkInterfaces", "ec2:DeleteNetworkInterface",
          "ec2:DescribeSubnets", "ec2:DescribeSecurityGroups", "ec2:DescribeVpcs",
          "ec2:AssignPrivateIpAddresses", "ec2:UnassignPrivateIpAddresses",
          "s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket", "s3:GetObjectAttributes",
          "sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes",
          "sqs:ChangeMessageVisibility", "sqs:GetQueueUrl",
          "kms:Decrypt", "kms:GenerateDataKey", "kms:Encrypt",
          "ses:SendEmail", "ses:SendRawEmail",
          "ssm:GetParameter", "ssm:GetParameters",
          "cognito-idp:Admin*",
          "lambda:InvokeFunction",
          "rds-db:connect",
          "bedrock:InvokeModel", # the AI bill reader (D-134), still switched off
        ]
        Resource = "*"
      },
      {
        Sid       = "IndiaOnly"
        Effect    = "Deny"
        NotAction = ["iam:*", "sts:*"]
        Resource  = "*"
        Condition = { StringNotEquals = { "aws:RequestedRegion" = ["ap-south-1", "ap-south-2"] } }
      },
    ]
  })
}

resource "aws_iam_policy" "deploy" {
  name        = "distsaas-github-deploy"
  description = "Kartaa: what the GitHub deploy role may do (#574)"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "Read"
        Effect = "Allow"
        Action = [
          "ec2:Describe*", "rds:Describe*", "rds:ListTagsForResource", "iam:Get*", "iam:List*", "lambda:Get*",
          "lambda:List*", "apigateway:GET", "cloudfront:Get*", "cloudfront:List*", "cloudfront:Describe*",
          "acm:Describe*", "acm:List*", "acm:Get*", "route53:Get*", "route53:List*", "logs:Describe*",
          "logs:List*", "cloudwatch:Describe*", "cloudwatch:List*", "cloudwatch:Get*", "events:Describe*",
          "events:List*", "sns:Get*", "sns:List*", "sqs:Get*", "sqs:List*", "ssm:Describe*", "kms:Describe*",
          "kms:List*", "kms:Get*", "cognito-idp:Describe*", "cognito-idp:List*", "cognito-idp:Get*", "ses:Get*",
          "ses:List*", "budgets:View*", "budgets:Describe*", "s3:ListAllMyBuckets", "sts:GetCallerIdentity",
        ]
        Resource = "*"
      },
      {
        Sid    = "ByService"
        Effect = "Allow"
        Action = [
          "ec2:CreateVpc", "ec2:DeleteVpc", "ec2:ModifyVpcAttribute", "ec2:*Subnet*", "ec2:*RouteTable*",
          "ec2:CreateRoute", "ec2:DeleteRoute", "ec2:ReplaceRoute", "ec2:*SecurityGroup*", "ec2:*VpcEndpoint*",
          "ec2:CreateTags", "ec2:DeleteTags", "ec2:DeleteNetworkInterface", "ec2:DetachNetworkInterface",
          "rds:*", "kms:*", "acm:*", "cloudfront:*", "route53:ChangeResourceRecordSets", "route53:ChangeTagsForResource",
          "apigateway:*", "cognito-idp:*", "ses:*", "logs:*", "cloudwatch:*", "lambda:CreateEventSourceMapping",
          "lambda:UpdateEventSourceMapping", "lambda:DeleteEventSourceMapping",
        ]
        Resource = "*"
      },
      {
        Sid    = "OwnNames"
        Effect = "Allow"
        Action = ["s3:*", "lambda:*", "sqs:*", "sns:*", "ssm:*", "events:*", "budgets:*"]
        Resource = [
          "arn:aws:s3:::${local.mine}", "arn:aws:s3:::${local.mine}/*",
          "arn:aws:lambda:*:${local.account}:function:${local.mine}",
          "arn:aws:sqs:*:${local.account}:${local.mine}", "arn:aws:sns:*:${local.account}:${local.mine}",
          "arn:aws:ssm:*:${local.account}:parameter/${local.mine}",
          "arn:aws:events:*:${local.account}:rule/${local.mine}",
          "arn:aws:budgets::${local.account}:budget/${local.mine}",
        ]
      },
      {
        # Terraform tags an SQS trigger (event source mapping) when it creates it; their ARNs end in a random id.
        Sid      = "TagEventSourceMappings"
        Effect   = "Allow"
        Action   = ["lambda:TagResource", "lambda:UntagResource", "lambda:ListTags"]
        Resource = "arn:aws:lambda:*:${local.account}:event-source-mapping:*"
      },
      {
        Sid       = "FunctionRolesWithBoundary"
        Effect    = "Allow"
        Action    = ["iam:CreateRole", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:AttachRolePolicy", "iam:DetachRolePolicy", "iam:PutRolePermissionsBoundary"]
        Resource  = local.role_arns
        Condition = { StringEquals = { "iam:PermissionsBoundary" = local.boundary } }
      },
      {
        Sid      = "FunctionRoles"
        Effect   = "Allow"
        Action   = ["iam:DeleteRole", "iam:UpdateRole", "iam:UpdateRoleDescription", "iam:UpdateAssumeRolePolicy", "iam:TagRole", "iam:UntagRole"]
        Resource = local.role_arns
      },
      {
        Sid       = "PassFunctionRolesToLambda"
        Effect    = "Allow"
        Action    = "iam:PassRole"
        Resource  = local.role_arns
        Condition = { StringEquals = { "iam:PassedToService" = "lambda.amazonaws.com" } }
      },
      {
        Sid       = "ServiceLinkedRoles"
        Effect    = "Allow"
        Action    = "iam:CreateServiceLinkedRole"
        Resource  = "*"
        Condition = { StringEquals = { "iam:AWSServiceName" = ["rds.amazonaws.com", "ops.apigateway.amazonaws.com"] } }
      },
      {
        Sid      = "NoNewPoliciesOrUnboundedRoles"
        Effect   = "Deny"
        Action   = ["iam:DeleteRolePermissionsBoundary", "iam:CreatePolicy*", "iam:DeletePolicy*", "iam:SetDefaultPolicyVersion"]
        Resource = "*"
      },
      {
        Sid      = "StateBucketSettingsAndHistory"
        Effect   = "Deny"
        Action   = ["s3:DeleteBucket*", "s3:PutBucket*", "s3:PutLifecycleConfiguration", "s3:PutEncryptionConfiguration", "s3:DeleteObjectVersion"]
        Resource = [local.state_arn, "${local.state_arn}/*"]
      },
      {
        Sid       = "NotItself"
        Effect    = "Deny"
        NotAction = ["iam:Get*", "iam:List*"]
        Resource  = [local.deploy_arn, local.boundary, "arn:aws:iam::${local.account}:policy/distsaas-github-deploy"]
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "deploy" {
  role       = aws_iam_role.deploy.name
  policy_arn = aws_iam_policy.deploy.arn
}

resource "aws_iam_role_policy_attachment" "deploy_admin" {
  count      = var.deploy_admin_fallback ? 1 : 0
  role       = aws_iam_role.deploy.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

moved {
  from = aws_iam_role_policy_attachment.deploy_admin
  to   = aws_iam_role_policy_attachment.deploy_admin[0]
}

# The deny below keeps it to India (D-094): outside Mumbai and Hyderabad it may only call the global services
# (IAM, STS, budgets, Route 53, and CloudFront with the us-east-1 certificate CloudFront needs for the site, D-148).
# ACM uses its own AWS-managed key there while it issues that certificate: it reads the key (kms:DescribeKey) and
# gives itself a grant on it (kms:CreateGrant, later kms:RetireGrant). Those three are let through outside India only
# when ACM makes the call on the deploy's behalf. None of them hold tenant data.
resource "aws_iam_role_policy" "deploy_india_only" {
  name = "india-only"
  role = aws_iam_role.deploy.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "IndiaOnly"
      Effect    = "Deny"
      NotAction = ["iam:*", "sts:*", "budgets:*", "cloudfront:*", "acm:*", "route53:*", "support:*", "health:*", "ce:*", "kms:DescribeKey", "kms:CreateGrant", "kms:RetireGrant"]
      Resource  = "*"
      Condition = { StringNotEquals = { "aws:RequestedRegion" = ["ap-south-1", "ap-south-2"] } }
      }, {
      Sid      = "KeyLookupOutsideIndiaOnlyForAcm"
      Effect   = "Deny"
      Action   = ["kms:DescribeKey", "kms:CreateGrant", "kms:RetireGrant"]
      Resource = "*"
      Condition = {
        StringNotEquals = { "aws:RequestedRegion" = ["ap-south-1", "ap-south-2"] }
        StringNotLike   = { "kms:ViaService" = "acm.*.amazonaws.com" }
      }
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
