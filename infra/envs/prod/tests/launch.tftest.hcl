# The production root planned with mocked providers: no AWS account, credentials or network (D-131, D-148). Run:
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
  mock_data "aws_route53_zone" {
    defaults = { zone_id = "Z0000000000000000000" }
  }
  # SES always gives an identity three DKIM tokens; the domain module makes one record for each.
  mock_data "aws_sesv2_email_identity" {
    defaults = { dkim_signing_attributes = [{ tokens = ["tok1", "tok2", "tok3"] }] }
  }
  # IAM documents must parse as JSON for the policies built from them.
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}
# The site's certificate is made through the us-east-1 provider (D-148).
mock_provider "aws" {
  alias = "us_east_1"
}
mock_provider "random" {}

variables {
  budget_alert_emails = ["alerts@example.in"]
}

run "site_and_api_are_on_kartaa_co_in_on_aws" {
  command = plan
  assert {
    condition     = output.app_url == "https://www.kartaa.co.in"
    error_message = "The site (landing page and app) is https://www.kartaa.co.in (D-148, #745)."
  }
  assert {
    condition     = output.api_origin == "https://api.kartaa.co.in"
    error_message = "The API is on its own sibling name in Mumbai (D-096)."
  }
  assert {
    condition     = output.web_bucket == "distsaas-prod-web-123456789012"
    error_message = "The web files are in the private web bucket behind CloudFront."
  }
  assert {
    condition     = output.upload_origin == "https://distsaas-prod-objects-123456789012.s3.ap-south-1.amazonaws.com"
    error_message = "The uploads bucket's Mumbai origin is named in CloudFront's CSP."
  }
  assert {
    condition     = module.domain.site_aliases == ["www.kartaa.co.in", "kartaa.co.in"]
    error_message = "CloudFront answers for www and the domain; www is first, so the bare domain redirects to it (#745)."
  }
  assert {
    condition     = module.domain.mail_from_domain == "mail.kartaa.co.in"
    error_message = "SES bounces go to mail.<domain> so SPF and DMARC align on our own name."
  }
}

run "another_domain_moves_every_name" {
  command = plan
  variables {
    domain = "example.in"
  }
  assert {
    condition     = output.app_url == "https://www.example.in" && output.api_origin == "https://api.example.in"
    error_message = "Every name follows the domain variable."
  }
}

run "the_lambda_caps_can_wait_for_the_quota" {
  command = plan
  variables {
    reserve_concurrency = false
  }
  assert {
    condition     = output.api_origin == "https://api.kartaa.co.in"
    error_message = "Planning without reserved concurrency (quota request pending, P-4) works."
  }
}

run "a_domain_with_a_path_or_capitals_is_refused" {
  command = plan
  variables {
    domain = "Kartaa.co.in/app"
  }
  expect_failures = [var.domain]
}

run "one_day_of_backups_while_on_the_aws_free_plan" {
  command = plan
  variables {
    db_backup_retention_days = 1
  }
  assert {
    condition     = output.api_origin == "https://api.kartaa.co.in"
    error_message = "Planning with DB_BACKUP_DAYS=1 (AWS Free plan, #653) works."
  }
}

run "backups_cannot_be_switched_off" {
  command = plan
  variables {
    db_backup_retention_days = 0
  }
  expect_failures = [var.db_backup_retention_days]
}
