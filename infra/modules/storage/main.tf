# The one private bucket for business files (D-036, D-039). Keys are
# <area>/b/<business>/<object>, with the areas of platform_common.storage.AREAS (kept in
# step by tests/tools/test_infra_areas.py). Files are only ever reached through
# short-lived presigned URLs that the API issues after checking the caller's business.
#
# Default encryption is SSE-KMS with our own key (H-4), so a presigned POST names no
# encryption field and a file can't be stored any other way. The bucket key cuts KMS
# requests to roughly one per object instead of one per read or write.

variable "name" { type = string }
variable "cors_origins" {
  description = "Origins the browser POSTs uploads from (the app domain)"
  type        = list(string)
  default     = []
  validation {
    condition     = alltrue([for o in var.cors_origins : can(regex("^https?://[^*/]+$", o))])
    error_message = "cors_origins must be exact origins (scheme and host, no path), never a wildcard."
  }
}
variable "noncurrent_version_days" {
  description = "How long an overwritten or deleted object's old version is kept"
  type        = number
  default     = 30
}
variable "upload_retention_days" {
  description = "TD-18, D-158 (#704): raw uploads are deleted this many days after upload. 730, so that no file goes before the annual GST return due date for its year (31 December after the financial year, at most 640 days after upload). Must equal the refdata imports.upload.keep_days row in force, which marks the file gone in the database; tests/tools/test_infra_retention.py checks it."
  type        = number
  default     = 730
}

locals {
  # One lifecycle rule per area, so no two of them cover the same key. The bucket-wide
  # delete-marker rule below only clears markers that no longer hide any version.
  areas = {
    uploads   = { expire_days = var.upload_retention_days, noncurrent_days = 1 }
    documents = { expire_days = null, noncurrent_days = var.noncurrent_version_days }
    exports   = { expire_days = null, noncurrent_days = var.noncurrent_version_days }
    branding  = { expire_days = null, noncurrent_days = var.noncurrent_version_days }
    # What the worker hands the PDF renderer (D-042). Nothing deletes an input: this rule
    # expires it after a day and its old version a day later, about two days at most.
    "render-input" = { expire_days = 1, noncurrent_days = 1 }
    # The audit log's CSV exports (LLD-2 §7): member names and reasons, kept a day. The
    # download link lives 60 seconds; a user who needs the file again exports again (EM, #108).
    "audit-exports" = { expire_days = 1, noncurrent_days = 1 }
    # "Download all your data" ZIPs (issue #699): every record of a business. Kept 7 days, the
    # same number as refdata account.data_export.keep_days; the owner exports again after that.
    "data-exports" = { expire_days = 7, noncurrent_days = 1 }
  }
}

data "aws_caller_identity" "current" {}

resource "aws_kms_key" "objects" {
  description             = "${var.name} business files"
  enable_key_rotation     = true
  deletion_window_in_days = 30
}

resource "aws_kms_alias" "objects" {
  name          = "alias/${var.name}-objects"
  target_key_id = aws_kms_key.objects.key_id
}

resource "aws_s3_bucket" "objects" {
  bucket = "${var.name}-objects-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_public_access_block" "objects" {
  bucket                  = aws_s3_bucket.objects.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "objects" {
  bucket = aws_s3_bucket.objects.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "objects" {
  bucket = aws_s3_bucket.objects.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.objects.arn
    }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_versioning" "objects" {
  bucket = aws_s3_bucket.objects.id
  versioning_configuration {
    status = "Enabled"
  }
}

# A year's raw uploads may go earlier, when the worker deletes them after that year's annual return (#706,
# D-162); the old version then lasts one more day under the same rule.
# Raw uploads go 730 days after upload (TD-18, D-158), and their old version a day later, so
# nothing of them outlives day 731. Render inputs go after a day, and their old version a
# day after that. The other areas keep files and drop old versions.
resource "aws_s3_bucket_lifecycle_configuration" "objects" {
  bucket     = aws_s3_bucket.objects.id
  depends_on = [aws_s3_bucket_versioning.objects]

  dynamic "rule" {
    for_each = local.areas
    content {
      id     = rule.key
      status = "Enabled"
      filter {
        prefix = "${rule.key}/"
      }
      dynamic "expiration" {
        for_each = rule.value.expire_days == null ? [] : [rule.value.expire_days]
        content {
          days = expiration.value
        }
      }
      noncurrent_version_expiration {
        noncurrent_days = rule.value.noncurrent_days
      }
      abort_incomplete_multipart_upload {
        days_after_initiation = 1
      }
    }
  }

  # An expired upload leaves a delete marker; once its old version is gone (day 731) the
  # marker hides nothing, and only this flag lets S3 remove it. It can't share an
  # expiration block with `days`, so it is a rule of its own.
  rule {
    id     = "expired-delete-markers"
    status = "Enabled"
    filter {}
    expiration {
      expired_object_delete_marker = true
    }
  }
}

resource "aws_s3_bucket_policy" "objects" {
  bucket = aws_s3_bucket.objects.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.objects.arn, "${aws_s3_bucket.objects.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.objects]
}

# Browser uploads are a presigned POST (H-4). GET lets our own site read a PDF it has a one-minute signed link for, so a
# phone can share the file itself (#793, D-177); a plain download needs no CORS. CORS opens nothing by itself: the bucket
# stays private and every read still needs a signed link.
resource "aws_s3_bucket_cors_configuration" "objects" {
  count  = length(var.cors_origins) > 0 ? 1 : 0
  bucket = aws_s3_bucket.objects.id
  cors_rule {
    allowed_methods = ["GET", "POST"]
    allowed_origins = var.cors_origins
    allowed_headers = ["*"]
    max_age_seconds = 3000
  }
}

output "bucket" { value = aws_s3_bucket.objects.bucket }
output "bucket_arn" { value = aws_s3_bucket.objects.arn }
output "kms_key_arn" { value = aws_kms_key.objects.arn }
output "areas" { value = keys(local.areas) }
