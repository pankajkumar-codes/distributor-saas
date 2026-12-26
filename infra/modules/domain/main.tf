# The product's domain on AWS (D-148): certificates and every DNS record, in the Route 53 hosted zone that
# infra/bootstrap made. The registrar (Spaceship) only points the domain's name servers at that zone.
#
#   www.<domain>, <domain>   the site (landing page and app), CloudFront; www.<domain> is the main address and
#                            <domain> redirects to it (../cdn, #745)
#   api.<domain>             the API, regional API Gateway in Mumbai (D-094, D-096): an alias record only,
#                            so DNS answers with the Mumbai endpoint and no traffic passes anything else
#   team.<domain>            the company's own area, a second CloudFront site (D-187), with its own certificate
#   mail.<domain>            SES's custom MAIL FROM (bounces; SPF), so mail passes DMARC on our own name
#   <token>._domainkey       SES DKIM, three records
#   <domain> MX              the mail provider that holds our own mailboxes (support@); SES only sends
#   <selector>._domainkey    the mail provider's DKIM key, so mail sent from our mailboxes is signed for our name
#   <domain> TXT             values other services ask for on the bare domain: the mail provider's check and SPF
#   _dmarc                   DMARC, report-only (p=none) until mail has been seen to pass
#
# CloudFront only accepts a certificate from us-east-1 (an AWS rule), so the site's certificate is made there.
# A certificate holds the public names and key only, no customer data; the API's certificate stays in Mumbai.
# Every certificate is DNS-validated here, so an apply waits until the name servers at the registrar point at
# this zone (docs/RUNBOOK.md, "First deploy").

terraform {
  required_providers {
    aws = {
      source                = "hashicorp/aws"
      configuration_aliases = [aws.us_east_1]
    }
  }
}

variable "domain" {
  description = "The registrable domain, e.g. kartaa.co.in. Its hosted zone must exist (infra/bootstrap)."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9-]+(\\.[a-z0-9-]+)+$", var.domain))
    error_message = "domain must be a bare lower-case name such as kartaa.co.in."
  }
}
variable "site_target" {
  description = "CloudFront distribution the site's names point at: its domain_name and hosted_zone_id."
  type        = object({ domain_name = string, zone_id = string })
}
variable "team_target" {
  description = "CloudFront distribution of the company's own area (D-187): its domain_name and hosted_zone_id."
  type        = object({ domain_name = string, zone_id = string })
}
variable "api_target" {
  description = "The API Gateway regional custom domain the api name points at: its target domain name and hosted zone id."
  type        = object({ domain_name = string, zone_id = string })
}
variable "mail" {
  description = "The SES identity for the domain (its id, from the stack) and the region SES sends from. Null: no mail records."
  type        = object({ identity = string, region = string })
  default     = null
}
variable "root_mx" {
  description = "Mail servers that receive mail for the bare domain, each as \"priority host\". Empty: the domain receives no mail."
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for v in var.root_mx : can(regex("^[0-9]+ [a-z0-9.-]+$", v))])
    error_message = "Each value is a priority, a space and a host, such as \"10 mx.example.in\"."
  }
}
variable "mailbox_dkim" {
  description = "The mail provider's DKIM public keys: selector => TXT value. SES's own three keys are apart from these."
  type        = map(string)
  default     = {}
  validation {
    condition     = alltrue([for v in values(var.mailbox_dkim) : startswith(v, "v=DKIM1;") && length(v) <= 255])
    error_message = "A DKIM value starts with v=DKIM1; and one TXT string holds at most 255 characters."
  }
}
variable "root_txt" {
  description = "TXT values on the bare domain. DNS holds them as one record set, so every service's value goes in this one list (at most one may start with v=spf1). They are public."
  type        = list(string)
  default     = []
  validation {
    condition     = length([for v in var.root_txt : v if startswith(v, "v=spf1")]) <= 1
    error_message = "A name may have only one SPF value: put every include in the same one."
  }
  validation {
    condition     = alltrue([for v in var.root_txt : length(v) <= 255])
    error_message = "One TXT string holds at most 255 characters."
  }
}

locals {
  api_name  = "api.${var.domain}"
  www_name  = "www.${var.domain}"
  team_name = "team.${var.domain}"
  mail_from = "mail.${var.domain}"
}

data "aws_route53_zone" "this" {
  name         = var.domain
  private_zone = false
}

# --- Certificates -------------------------------------------------------------------------------------------

resource "aws_acm_certificate" "site" {
  provider                  = aws.us_east_1
  domain_name               = var.domain
  subject_alternative_names = [local.www_name]
  validation_method         = "DNS"
  lifecycle {
    create_before_destroy = true
  }
}

# Its own certificate, so adding it does not replace the site's.
resource "aws_acm_certificate" "team" {
  provider          = aws.us_east_1
  domain_name       = local.team_name
  validation_method = "DNS"
  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_acm_certificate" "api" {
  domain_name       = local.api_name
  validation_method = "DNS"
  lifecycle {
    create_before_destroy = true
  }
}

locals {
  # Keyed by the names being validated, which are known at plan time; the record each needs is not.
  validation = {
    (var.domain)      = aws_acm_certificate.site.domain_validation_options
    (local.www_name)  = aws_acm_certificate.site.domain_validation_options
    (local.team_name) = aws_acm_certificate.team.domain_validation_options
    (local.api_name)  = aws_acm_certificate.api.domain_validation_options
  }
}

resource "aws_route53_record" "validation" {
  for_each        = local.validation
  zone_id         = data.aws_route53_zone.this.zone_id
  name            = one([for o in each.value : o.resource_record_name if o.domain_name == each.key])
  type            = one([for o in each.value : o.resource_record_type if o.domain_name == each.key])
  records         = [one([for o in each.value : o.resource_record_value if o.domain_name == each.key])]
  ttl             = 300
  allow_overwrite = true
}

resource "aws_acm_certificate_validation" "site" {
  provider                = aws.us_east_1
  certificate_arn         = aws_acm_certificate.site.arn
  validation_record_fqdns = [for name in [var.domain, local.www_name] : aws_route53_record.validation[name].fqdn]
}

resource "aws_acm_certificate_validation" "team" {
  provider                = aws.us_east_1
  certificate_arn         = aws_acm_certificate.team.arn
  validation_record_fqdns = [aws_route53_record.validation[local.team_name].fqdn]
}

resource "aws_acm_certificate_validation" "api" {
  certificate_arn         = aws_acm_certificate.api.arn
  validation_record_fqdns = [aws_route53_record.validation[local.api_name].fqdn]
}

# Only Amazon's certificate authority may issue certificates for the domain.
resource "aws_route53_record" "caa" {
  zone_id = data.aws_route53_zone.this.zone_id
  name    = var.domain
  type    = "CAA"
  ttl     = 3600
  records = ["0 issue \"amazon.com\"", "0 issuewild \";\""]
}

# --- The site and the API -------------------------------------------------------------------------------------

resource "aws_route53_record" "site" {
  for_each = { for pair in setproduct([var.domain, local.www_name], ["A", "AAAA"]) : "${pair[0]} ${pair[1]}" => { name = pair[0], type = pair[1] } }
  zone_id  = data.aws_route53_zone.this.zone_id
  name     = each.value.name
  type     = each.value.type
  alias {
    name                   = var.site_target.domain_name
    zone_id                = var.site_target.zone_id
    evaluate_target_health = false
  }
}

resource "aws_route53_record" "team" {
  for_each = toset(["A", "AAAA"])
  zone_id  = data.aws_route53_zone.this.zone_id
  name     = local.team_name
  type     = each.key
  alias {
    name                   = var.team_target.domain_name
    zone_id                = var.team_target.zone_id
    evaluate_target_health = false
  }
}

resource "aws_route53_record" "api" {
  zone_id = data.aws_route53_zone.this.zone_id
  name    = local.api_name
  type    = "A"
  alias {
    name                   = var.api_target.domain_name
    zone_id                = var.api_target.zone_id
    evaluate_target_health = false
  }
}

# --- Mail (SES) -----------------------------------------------------------------------------------------------

# Read from SES rather than from the identity resource, so the tokens are only used once SES has made them.
data "aws_sesv2_email_identity" "mail" {
  count          = var.mail == null ? 0 : 1
  email_identity = var.mail.identity
}

locals {
  dkim_tokens = var.mail == null ? [] : data.aws_sesv2_email_identity.mail[0].dkim_signing_attributes[0].tokens
}

# SES Easy DKIM always gives three tokens; count, not for_each, because the tokens are only known after the apply.
resource "aws_route53_record" "dkim" {
  count   = var.mail == null ? 0 : 3
  zone_id = data.aws_route53_zone.this.zone_id
  name    = "${local.dkim_tokens[count.index]}._domainkey.${var.domain}"
  type    = "CNAME"
  ttl     = 1800
  records = ["${local.dkim_tokens[count.index]}.dkim.amazonses.com"]
  lifecycle {
    precondition {
      condition     = length(local.dkim_tokens) == 3
      error_message = "SES gave the domain's identity other than three DKIM tokens."
    }
  }
}

resource "aws_route53_record" "mail_from_mx" {
  count   = var.mail == null ? 0 : 1
  zone_id = data.aws_route53_zone.this.zone_id
  name    = local.mail_from
  type    = "MX"
  ttl     = 1800
  records = ["10 feedback-smtp.${var.mail.region}.amazonses.com"]
}

resource "aws_route53_record" "mail_from_spf" {
  count   = var.mail == null ? 0 : 1
  zone_id = data.aws_route53_zone.this.zone_id
  name    = local.mail_from
  type    = "TXT"
  ttl     = 1800
  records = ["v=spf1 include:amazonses.com ~all"]
}

# Report-only to start. Tighten to p=quarantine once SES mail is seen to pass DKIM and SPF on our own name
# (and add rua=mailto:... when a mailbox exists to receive reports).
resource "aws_route53_record" "dmarc" {
  count   = var.mail == null ? 0 : 1
  zone_id = data.aws_route53_zone.this.zone_id
  name    = "_dmarc.${var.domain}"
  type    = "TXT"
  ttl     = 1800
  records = ["v=DMARC1; p=none"]
}

# The bare domain's mail (our own mailboxes) is apart from SES's sending: SES's bounces go to mail.<domain>, which keeps
# its own MX and SPF above.
resource "aws_route53_record" "root_mx" {
  count   = length(var.root_mx) == 0 ? 0 : 1
  zone_id = data.aws_route53_zone.this.zone_id
  name    = var.domain
  type    = "MX"
  ttl     = 300
  records = var.root_mx
}

resource "aws_route53_record" "mailbox_dkim" {
  for_each = var.mailbox_dkim
  zone_id  = data.aws_route53_zone.this.zone_id
  name     = "${each.key}._domainkey.${var.domain}"
  type     = "TXT"
  ttl      = 300
  records  = [each.value]
}

resource "aws_route53_record" "root_txt" {
  count   = length(var.root_txt) == 0 ? 0 : 1
  zone_id = data.aws_route53_zone.this.zone_id
  name    = var.domain
  type    = "TXT"
  ttl     = 300
  records = var.root_txt
}

output "root_mx" { value = one(aws_route53_record.root_mx[*].records) }
output "mailbox_dkim" { value = { for r in aws_route53_record.mailbox_dkim : r.name => one(r.records) } }
output "root_txt" { value = one(aws_route53_record.root_txt[*].records) }
output "zone_id" { value = data.aws_route53_zone.this.zone_id }
# The first name is the site's one public address (the stack makes it CloudFront's canonical host, #745); the
# other redirects to it. The certificate covers both and does not depend on this order.
output "site_aliases" { value = [local.www_name, var.domain] }
output "team_name" { value = local.team_name }
output "team_certificate_arn" { value = aws_acm_certificate_validation.team.certificate_arn }
output "api_name" { value = local.api_name }
output "mail_from_domain" { value = local.mail_from }
# Validated: anything given these waits until the certificate is issued.
output "site_certificate_arn" { value = aws_acm_certificate_validation.site.certificate_arn }
output "api_certificate_arn" { value = aws_acm_certificate_validation.api.certificate_arn }
