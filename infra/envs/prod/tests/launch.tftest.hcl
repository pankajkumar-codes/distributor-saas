# The production root planned with mocked providers: no AWS account, credentials or network (D-131). Run:
#   terraform -chdir=infra/envs/prod init -backend=false && terraform -chdir=infra/envs/prod test
# It checks the launch switches, not AWS itself: a mock accepts any value a real API would refuse.

mock_provider "aws" {
  mock_data "aws_region" {
    defaults = { name = "ap-south-1" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_availability_zones" {
    defaults = { names = ["ap-south-1a", "ap-south-1b", "ap-south-1c"] }
  }
  # IAM documents must parse as JSON for the policies built from them.
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}
mock_provider "random" {}

variables {
  web_origins         = ["https://example.in"]
  api_domain          = "api.example.in"
  api_certificate_arn = "arn:aws:acm:ap-south-1:123456789012:certificate/00000000-0000-0000-0000-000000000000"
  budget_alert_emails = ["alerts@example.in"]
}

run "cloudflare_pages_is_the_default_web_host" {
  command = plan
  assert {
    condition     = output.cdn_distribution_id == "" && output.web_bucket == ""
    error_message = "With Cloudflare Pages no CloudFront distribution or web bucket is planned."
  }
  assert {
    condition     = output.app_url == "https://example.in"
    error_message = "app_url is the app's own origin on Cloudflare Pages."
  }
  assert {
    condition     = output.upload_origin == "https://distsaas-prod-objects-123456789012.s3.ap-south-1.amazonaws.com"
    error_message = "The uploads bucket's Mumbai origin is passed to the Pages worker's CSP."
  }
  assert {
    condition     = output.api_origin == "https://api.example.in"
    error_message = "The API is on its own sibling name (D-096)."
  }
}

run "cloudfront_fallback_still_plans" {
  command = plan
  variables {
    web_host = "cloudfront"
  }
  assert {
    condition     = output.web_bucket == "distsaas-prod-web-123456789012"
    error_message = "The CloudFront fallback plans its private web bucket."
  }
}

run "the_lambda_caps_can_wait_for_the_quota" {
  command = plan
  variables {
    reserve_concurrency = false
  }
  assert {
    condition     = output.api_origin == "https://api.example.in"
    error_message = "Planning without reserved concurrency (quota request pending, P-4) works."
  }
}

run "an_unknown_web_host_is_refused" {
  command = plan
  variables {
    web_host = "vercel"
  }
  expect_failures = [var.web_host]
}
