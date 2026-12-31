# The production root planned with mocked providers: no AWS account, credentials or network (D-131, D-148). Run:
#   terraform -chdir=infra/envs/prod init -backend=false && terraform -chdir=infra/envs/prod test
# It checks the launch switches, not AWS itself: a mock accepts any value a real API would refuse.

mock_provider "aws" {
  mock_data "aws_region" {
    defaults = { region = "ap-south-1" }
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
  # The company's own area (D-187): its own bucket and name, an origin the API accepts, hidden from search engines.
  assert {
    condition     = output.team_web_bucket == "distsaas-prod-team-web-123456789012"
    error_message = "The company area's files are in a bucket of their own."
  }
  assert {
    condition     = module.domain.team_name == "team.kartaa.co.in"
    error_message = "The company area is at team.kartaa.co.in."
  }
  assert {
    condition     = output.team_noindex == "noindex, nofollow, noarchive"
    error_message = "Every answer of the company area tells search engines to stay away."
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

run "zoho_holds_the_domains_mailboxes" {
  command = plan
  assert {
    condition     = module.domain.root_mx == toset(["10 mx.zoho.in", "20 mx2.zoho.in", "50 mx3.zoho.in"])
    error_message = "Mail to the bare domain goes to Zoho's India servers."
  }
  assert {
    condition     = module.domain.root_txt == toset(["zoho-verification=zb90778782.zmverify.zoho.in", "v=spf1 include:zohomail.in ~all"])
    error_message = "The bare domain's TXT record holds Zoho's verification value and its SPF."
  }
  assert {
    condition     = keys(module.domain.mailbox_dkim) == ["zmail._domainkey.kartaa.co.in"]
    error_message = "Zoho's DKIM key is on its own selector, apart from the three of SES."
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

run "slow_api_answers_raise_an_alarm" {
  command = plan
  assert {
    condition     = module.stack.api_p95_latency_alarm.extended_statistic == "p95" && module.stack.api_p95_latency_alarm.threshold == 3000
    error_message = "An alarm watches the API's p95 answer time, over 3 seconds (#755)."
  }
  assert {
    condition     = module.stack.api_p95_latency_alarm.datapoints_to_alarm == 3 && module.stack.api_p95_latency_alarm.evaluation_periods == 5
    error_message = "One slow period never trips it: 3 of 5 five-minute periods."
  }
}

run "every_database_function_has_a_statement_limit_and_json_logs" {
  command = plan
  assert {
    condition     = module.stack.db_statement_timeouts == { api = "25000", retention = "896000", worker = "896000" }
    error_message = "Each function that uses the database stops a statement 4 s before its own timeout; the API at 25 s (#753)."
  }
  assert {
    condition     = alltrue([for f in module.stack.log_formats : f == "JSON"])
    error_message = "Every function writes JSON log lines (#754)."
  }
}

run "a_big_zip_cannot_take_every_lambda" {
  command = plan
  assert {
    condition     = module.stack.worker_max_concurrency == 5
    error_message = "The jobs queue starts at most 5 workers at once, so a zip of many files does not open dozens of database connections at one moment (#945)."
  }
}

run "a_normal_deploy_loads_refdata" {
  command = plan
  assert {
    condition     = module.stack.migrate_input == "{}"
    error_message = "A normal deploy runs the migrator with its refdata load."
  }
}

run "a_rollback_leaves_the_loaded_refdata" {
  command = plan
  variables {
    skip_refdata = true
  }
  assert {
    condition     = jsondecode(module.stack.migrate_input).skip_refdata == true
    error_message = "A rollback skips the refdata load: an earlier commit's files would be refused (#756)."
  }
}
