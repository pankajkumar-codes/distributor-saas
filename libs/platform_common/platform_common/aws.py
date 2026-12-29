"""AWS adapters: SqsQueue, S3ObjectStore, SesSender, get_parameter and cognito_client.

This is the only module that imports boto3, and it is loaded only on Lambda: by the
app's start-up code when JOBS_QUEUE_URL / UPLOADS_BUCKET / MAIL_QUEUE_URL are set, by
`secrets` for a `*_PARAM` setting, and by the mailer Lambda. Tests and local runs use
FakeQueue, InlineQueue, LocalObjectStore and FakeMailer and never load this file.
"""

import json
from datetime import timedelta

import boto3

from .clock import Clock
from .regions import check_endpoints, configured_region
from .storage import (
    AREAS,
    GET_EXPIRY_SECONDS,
    POST_EXPIRY_SECONDS,
    ObjectInfo,
    PresignedPost,
    business_prefixes,
    StoredObject,
    check_key,
    content_disposition,
)


class SqsQueue:
    def __init__(self, queue_url: str, client=None):
        self.queue_url = queue_url
        self.client = client or boto3.client("sqs", config=client_config())

    def send(self, body: dict) -> None:
        self.client.send_message(QueueUrl=self.queue_url, MessageBody=json.dumps(body, sort_keys=True))

    def retry_in(self, receipt_handle: str, seconds: int) -> None:
        self.client.change_message_visibility(QueueUrl=self.queue_url, ReceiptHandle=receipt_handle, VisibilityTimeout=seconds)


class S3ObjectStore:
    """One private bucket whose default encryption is SSE-KMS with our key (H-4), so no
    call here names encryption. The signer's role needs kms:GenerateDataKey on that key."""

    def __init__(self, bucket: str, client=None, clock: Clock | None = None):
        self.bucket = bucket
        # Virtual-hosted addressing puts the region in the host (bucket.s3.<region>.amazonaws.com).
        # boto3's default for a presigned POST is the global bucket.s3.amazonaws.com, which a
        # browser cannot follow across the redirect S3 sends for a bucket outside us-east-1,
        # and which the CSP (connect-src, form-action) does not name.
        self.client = client or boto3.client("s3", config=client_config(s3={"addressing_style": "virtual"}))
        self.clock = clock or Clock()

    def presign_post(self, business_id, key, *, max_bytes, content_type=None) -> PresignedPost:
        check_key(business_id, key)
        if max_bytes < 1:
            raise ValueError("max_bytes must be at least 1")
        # generate_presigned_post adds an exact {"key": key} condition itself.
        fields, conditions = {}, [["content-length-range", 1, max_bytes]]
        if content_type is not None:
            fields["Content-Type"] = content_type
            conditions.append({"Content-Type": content_type})
        expires_at = self.clock.now() + timedelta(seconds=POST_EXPIRY_SECONDS)
        post = self.client.generate_presigned_post(
            Bucket=self.bucket, Key=key, Fields=fields, Conditions=conditions, ExpiresIn=POST_EXPIRY_SECONDS
        )
        return PresignedPost(post["url"], post["fields"], expires_at)

    def presign_get(self, business_id, key, *, download_name=None) -> str:
        check_key(business_id, key)
        params = {"Bucket": self.bucket, "Key": key}
        if download_name:
            params["ResponseContentDisposition"] = content_disposition(download_name)
        return self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=GET_EXPIRY_SECONDS)

    def head(self, business_id, key) -> ObjectInfo | None:
        check_key(business_id, key)
        try:
            r = self.client.head_object(Bucket=self.bucket, Key=key)
        except self.client.exceptions.ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            raise
        return ObjectInfo(r["ContentLength"], r.get("ContentType"))

    def get_bytes(self, business_id, key) -> bytes:
        check_key(business_id, key)
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def put(self, business_id, key, data, content_type) -> None:
        check_key(business_id, key)
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)

    def delete(self, business_id, key) -> None:
        check_key(business_id, key)
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def delete_business(self, business_id) -> int:
        """Lists each app area's prefix of the business and deletes in batches of up to 1,000 keys. The bucket is
        versioned, so S3 keeps each deleted object as an old version until its area's lifecycle rule expires it
        (infra/modules/storage, at most 30 days); the role has no right to delete old versions itself."""
        n = 0
        for prefix in business_prefixes(business_id):
            for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
                keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                for i in range(0, len(keys), 1000):
                    out = self.client.delete_objects(Bucket=self.bucket, Delete={"Objects": keys[i:i + 1000],
                                                                                  "Quiet": True})
                    if out.get("Errors"):
                        raise RuntimeError(f"S3 refused {len(out['Errors'])} deletes under one business")
                    n += len(keys[i:i + 1000])
        return n

    def list_objects(self, business_id, area) -> list[StoredObject]:
        """Every current object of one business in one area. The role needs s3:ListBucket on that prefix."""
        if area not in AREAS:
            raise ValueError(f"unknown storage area {area!r}")
        out = []
        pages = self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=f"{area}/b/{business_id}/")
        for page in pages:
            out += [StoredObject(o["Key"], o["LastModified"], o["Size"]) for o in page.get("Contents", [])]
        return out


class SesSender:
    """Sends one email through SES v2 from our verified domain: the plain-text part, and the HTML part when given
    (SES builds multipart/alternative from the two, #676). The mailer
    Lambda's role may call ses:SendEmail on that identity, and (for the SES sandbox's
    recipient check, #665) on the account's other identities only as no-reply@ that domain."""

    def __init__(self, from_address: str, client=None):
        self.from_address = from_address
        self.client = client or boto3.client("sesv2", config=client_config())

    def send(self, to: str, subject: str, body: str, html: str | None = None) -> str:
        parts = {"Text": {"Data": body, "Charset": "UTF-8"}}
        if html:
            parts["Html"] = {"Data": html, "Charset": "UTF-8"}
        r = self.client.send_email(
            FromEmailAddress=self.from_address,
            Destination={"ToAddresses": [to]},
            Content={"Simple": {"Subject": {"Data": subject, "Charset": "UTF-8"}, "Body": parts}},
        )
        return r["MessageId"]


def client_config(*, read_timeout: int = 5, attempts: int = 3, **extra):
    """The one botocore Config for every client this module builds (Cognito, SQS, S3,
    SES and Parameter Store). API requests wait on these calls, so a slow one fails fast
    instead of holding the request until API Gateway's 29 s limit: 2 s to connect, 5 s
    per read (botocore's default is 60 s each), and standard retries with 3 attempts in
    all, the first included (botocore's max_attempts would count retries only).
    read_timeout bounds each socket read, not a whole transfer, so a large S3 object is
    not cut off by it.
    botocore is imported here, not at the top, so this module loads without it (the
    platform_common tests replace boto3 with a stand-in).
    Tenant data stays in India (D-094): the client is pinned to the configured region, which must be Mumbai or
    Hyderabad, and an endpoint override must point at this computer or an Indian regional host; otherwise this
    raises and the function fails at start-up instead of sending data abroad."""
    from botocore.config import Config

    check_endpoints()
    return Config(
        region_name=configured_region(),
        connect_timeout=2,
        read_timeout=read_timeout,
        retries={"mode": "standard", "total_max_attempts": attempts},
        **extra,
    )


def cognito_client():
    """The cognito-idp client identity's CognitoAuthProvider drives (LLD-1 §7.2). Built
    here because boto3 is imported only in this module (D-039)."""
    return boto3.client("cognito-idp", config=client_config())


# The AI bill reader's call (#595, #851). Converse answers only once the model has written its whole reply, which for a
# bill takes well over the 5 s every other client waits, so with the shared config every read timed out and was retried
# twice, each try a paid call. It runs in the worker (15-minute limit), never in an API request, so it may wait longer;
# one retry only, because every attempt is paid for.
BEDROCK_READ_TIMEOUT = 120
BEDROCK_ATTEMPTS = 2


def bedrock_client():
    """The bedrock-runtime client for the AI bill reader. Pinned to India like every other client here; the reader itself
    refuses any model or profile that would run elsewhere."""
    return boto3.client("bedrock-runtime", config=client_config(read_timeout=BEDROCK_READ_TIMEOUT,
                                                                 attempts=BEDROCK_ATTEMPTS))


def get_parameter(name: str) -> str:
    """A Parameter Store SecureString, decrypted (the aws/ssm key)."""
    ssm = boto3.client("ssm", config=client_config())
    return ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
