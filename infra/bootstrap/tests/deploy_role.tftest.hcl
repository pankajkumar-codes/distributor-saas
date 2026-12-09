# The deploy role's rights (#574, D-149) with a mocked AWS provider: no account, credentials or network. Run:
#   terraform -chdir=infra/bootstrap init -backend=false && terraform -chdir=infra/bootstrap test
# It checks what the policies say, not what AWS would accept: the first real deploy is that check.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
}

run "no_administrator_access_unless_the_fallback_is_on" {
  command = plan
  assert {
    condition     = length(aws_iam_role_policy_attachment.deploy_admin) == 0
    error_message = "AdministratorAccess must not be attached by default (#574)."
  }
  assert {
    condition     = aws_iam_role_policy_attachment.deploy.role == "distsaas-github-deploy"
    error_message = "The deploy role must carry the least-privilege policy."
  }
}

run "roles_the_deploy_role_makes_must_carry_the_function_boundary" {
  command = plan
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_policy.deploy.policy).Statement :
      try(s.Condition.StringEquals["iam:PermissionsBoundary"], "") == "arn:aws:iam::123456789012:policy/distsaas-function-boundary"
      if s.Effect == "Allow" && length(setintersection(toset(flatten([try(s.Action, [])])), toset(["iam:CreateRole", "iam:PutRolePolicy", "iam:AttachRolePolicy"]))) > 0
    ])
    error_message = "Creating a role or giving it rights must require the function boundary."
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_policy.deploy.policy).Statement :
      !contains(flatten([try(s.Action, [])]), "iam:*") && !contains(flatten([try(s.Action, [])]), "*") if s.Effect == "Allow"
    ])
    error_message = "No Allow may grant every IAM action or every action."
  }
  assert {
    condition     = length(replace(aws_iam_policy.deploy.policy, " ", "")) <= 6144
    error_message = "A managed IAM policy is at most 6,144 characters."
  }
  assert {
    condition = alltrue([
      for a in flatten([for s in jsondecode(aws_iam_policy.function_boundary.policy).Statement : try(s.Action, []) if s.Effect == "Allow"]) :
      !startswith(a, "iam:") && !startswith(a, "sts:")
    ])
    error_message = "A function role must never get IAM or STS rights."
  }
}

run "the_fallback_attaches_administrator_access_again" {
  command = plan
  variables {
    deploy_admin_fallback = true
  }
  assert {
    condition     = aws_iam_role_policy_attachment.deploy_admin[0].policy_arn == "arn:aws:iam::aws:policy/AdministratorAccess"
    error_message = "deploy_admin_fallback = true is the escape hatch for a missing permission."
  }
}

# The first deploy failed with "Not authorized to perform sts:AssumeRoleWithWebIdentity": this repository was made
# after 15 July 2026, so GitHub's token subject carries the owner and repository ids.
run "the_deploy_role_trusts_the_id_form_of_the_github_subject" {
  command = plan
  override_resource {
    target          = aws_iam_openid_connect_provider.github
    override_during = plan
    values          = { arn = "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com" }
  }
  assert {
    condition = contains(
      jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"],
      "repo:pankajkumar-codes@13355077/distributor-saas@1415858118:environment:prod"
    )
    error_message = "The deploy role must trust repo:owner@id/name@id:environment:prod."
  }
  assert {
    condition = alltrue([
      for s in jsondecode(aws_iam_role.deploy.assume_role_policy).Statement[0].Condition.StringEquals["token.actions.githubusercontent.com:sub"] :
      endswith(s, ":environment:prod") && !strcontains(s, "*")
    ])
    error_message = "Only the prod environment, exactly, with no wildcard."
  }
}

# The first apply (run 48187119445) stopped on these two: ACM's key lookup for the CloudFront site certificate,
# and tagging the SQS triggers. Both are allowed now, and nothing else outside India.
run "the_first_apply_s_missing_rights_are_granted" {
  command = plan
  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_policy.deploy.policy).Statement :
      s.Effect == "Allow" && contains(flatten([s.Action]), "lambda:TagResource") && strcontains(jsonencode(s.Resource), "event-source-mapping")
    ])
    error_message = "The deploy role must be able to tag the SQS event source mappings it creates."
  }
  assert {
    condition = anytrue([
      for s in jsondecode(aws_iam_role_policy.deploy_india_only.policy).Statement :
      try(s.Action, []) == ["kms:DescribeKey", "kms:CreateGrant", "kms:RetireGrant"] && try(s.Condition.StringNotLike["kms:ViaService"], "") == "acm.*.amazonaws.com" && s.Effect == "Deny"
    ])
    error_message = "Outside India, ACM's key calls must be denied unless ACM makes them."
  }
  assert {
    condition = alltrue([
      for a in jsondecode(aws_iam_role_policy.deploy_india_only.policy).Statement[0].NotAction :
      !startswith(a, "kms:") || contains(["kms:DescribeKey", "kms:CreateGrant", "kms:RetireGrant"], a)
    ])
    error_message = "No other KMS action may leave India, and these three only through ACM."
  }
}
