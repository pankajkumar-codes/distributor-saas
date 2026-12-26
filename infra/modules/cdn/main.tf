# CloudFront serves the PUBLIC STATIC web files (and the landing page) from a private bucket through Origin
# Access Control, and nothing else. The API is not behind it: CloudFront is a global network whose edges and
# caches can sit outside India, and the API carries tenant data (D-094). The browser calls the API directly at
# its own regional endpoint in Mumbai (infra/modules/api), a sibling name of this site so the
# SameSite=Strict refresh cookie still works (TD-4b).
#
# In prod the site is on the product's domain and www (D-148, infra/modules/domain makes the us-east-1
# certificate); without `aliases` it is on the *.cloudfront.net name.

variable "name" { type = string }
variable "api_origin" {
  description = "https:// origin the browser calls for the API (the API Gateway custom domain). The CSP names it in connect-src; the page is not allowed to call any other host."
  type        = string
  validation {
    condition     = can(regex("^https://[a-z0-9.-]+$", var.api_origin))
    error_message = "api_origin must be an https:// origin with no path, port or wildcard."
  }
}
variable "aliases" {
  type    = list(string)
  default = []
}
variable "canonical_host" {
  description = "The site's one public name (the first alias). Any other host name (the bare domain, the cloudfront.net name) is redirected to it with a 301, so a browser only ever holds the app on one origin. Empty: no redirect."
  type        = string
  default     = ""
  validation {
    condition     = can(regex("^[a-z0-9.-]*$", var.canonical_host))
    error_message = "canonical_host must be a bare host name."
  }
}
variable "acm_certificate_arn" {
  description = "Certificate for the aliases, issued in us-east-1. Empty for the CloudFront name."
  type        = string
  default     = ""
}
variable "upload_origin" {
  description = "https:// origin of the uploads bucket in its own region (virtual-hosted style). The browser POSTs a file straight to it on a presigned POST, so the CSP must allow it in connect-src (fetch/XHR) and form-action (a plain form). Empty leaves both at 'self'."
  type        = string
  default     = ""
  validation {
    condition     = var.upload_origin == "" || can(regex("^https://[a-z0-9.-]+$", var.upload_origin))
    error_message = "upload_origin must be an https:// origin with no path, port or wildcard."
  }
}
variable "viewer_request" {
  description = "The CloudFront function file that picks what a path gets: the site's (viewer_request.js) or the company area's (team_viewer_request.js, D-187)."
  type        = string
  default     = "viewer_request.js"
}
variable "internal" {
  description = "The company's own area (D-187): every answer tells search engines to stay away, and the bucket, which holds only built files, is emptied when a rollback to a version without it removes it."
  type        = bool
  default     = false
}
variable "price_class" {
  description = "PriceClass_200 includes edge locations in India."
  type        = string
  default     = "PriceClass_200"
}

data "aws_caller_identity" "current" {}

data "aws_cloudfront_cache_policy" "optimized" { name = "Managed-CachingOptimized" }

resource "aws_s3_bucket" "web" {
  bucket        = "${var.name}-web-${data.aws_caller_identity.current.account_id}"
  force_destroy = var.internal
}

resource "aws_s3_bucket_public_access_block" "web" {
  bucket                  = aws_s3_bucket.web.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "web" {
  bucket = aws_s3_bucket.web.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "web" {
  bucket = aws_s3_bucket.web.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_cloudfront_origin_access_control" "web" {
  name                              = "${var.name}-web"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

# Only this distribution may read the web files.
resource "aws_s3_bucket_policy" "web" {
  bucket = aws_s3_bucket.web.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "CloudFrontRead"
        Effect    = "Allow"
        Principal = { Service = "cloudfront.amazonaws.com" }
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.web.arn}/*"
        Condition = { StringEquals = { "AWS:SourceArn" = aws_cloudfront_distribution.this.arn } }
      },
      {
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource  = [aws_s3_bucket.web.arn, "${aws_s3_bucket.web.arn}/*"]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      },
    ]
  })
  depends_on = [aws_s3_bucket_public_access_block.web]
}

# Which file a path gets (viewer_request.js, tested by routing.test.mjs): "/" is the landing page for a
# visitor and the app's index.html for someone signed in (the app's `kartaa_in` hint cookie); /styles.css and
# /fonts/* are the landing page's files under _landing/; /signin, /signup and the app's other routes get
# index.html; another host name is redirected to canonical_host. It runs before the cache lookup, so the two
# pages have separate cache entries.
resource "aws_cloudfront_function" "spa" {
  name    = "${var.name}-spa"
  runtime = "cloudfront-js-2.0"
  publish = true
  code    = replace(file("${path.module}/${var.viewer_request}"), "var CANONICAL_HOST = '';", "var CANONICAL_HOST = '${var.canonical_host}';")
}

locals {
  # form-action does not fall back to default-src, so it is named as well as connect-src.
  upload_src = var.upload_origin == "" ? "" : " ${var.upload_origin}"
  csp        = "default-src 'self'; img-src 'self' data: blob:; connect-src 'self' ${var.api_origin}${local.upload_src}; frame-ancestors 'none'; base-uri 'none'; form-action 'self'${local.upload_src}"
}

# LLD-1 §11.5.
resource "aws_cloudfront_response_headers_policy" "security" {
  name = "${var.name}-security"
  security_headers_config {
    content_security_policy {
      content_security_policy = local.csp
      override                = true
    }
    strict_transport_security {
      access_control_max_age_sec = 31536000
      include_subdomains         = false
      preload                    = false
      override                   = true
    }
    content_type_options {
      override = true
    }
    referrer_policy {
      referrer_policy = "same-origin"
      override        = true
    }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
  }
  dynamic "custom_headers_config" {
    for_each = var.internal ? [1] : []
    content {
      items {
        header   = "X-Robots-Tag"
        value    = "noindex, nofollow, noarchive"
        override = true
      }
    }
  }
}

resource "aws_cloudfront_distribution" "this" {
  enabled             = true
  comment             = var.name
  default_root_object = "index.html"
  price_class         = var.price_class
  http_version        = "http2and3"
  is_ipv6_enabled     = true
  aliases             = var.aliases

  origin {
    origin_id                = "web"
    domain_name              = aws_s3_bucket.web.bucket_regional_domain_name
    origin_access_control_id = aws_cloudfront_origin_access_control.web.id
  }

  default_cache_behavior {
    target_origin_id           = "web"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.optimized.id
    response_headers_policy_id = aws_cloudfront_response_headers_policy.security.id
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa.arn
    }
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = var.acm_certificate_arn == ""
    acm_certificate_arn            = var.acm_certificate_arn == "" ? null : var.acm_certificate_arn
    ssl_support_method             = var.acm_certificate_arn == "" ? null : "sni-only"
    minimum_protocol_version       = var.acm_certificate_arn == "" ? "TLSv1" : "TLSv1.2_2021"
  }
}

output "robots_header" { value = one([for i in flatten(aws_cloudfront_response_headers_policy.security.custom_headers_config[*].items[*]) : i.value]) }
output "domain_name" { value = aws_cloudfront_distribution.this.domain_name }
output "hosted_zone_id" { value = aws_cloudfront_distribution.this.hosted_zone_id }
output "distribution_id" { value = aws_cloudfront_distribution.this.id }
output "web_bucket" { value = aws_s3_bucket.web.bucket }
