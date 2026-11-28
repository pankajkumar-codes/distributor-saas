"""Optional smoke test of our AWS adapters against a local AWS emulator (R1-M11 prep). Not part of CI.

    AWS_ENDPOINT_URL=https://127.0.0.1:9297 AWS_CA_BUNDLE=<the emulator's certificate> \
    AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=ap-south-1 \
    python scripts/emulator_smoke.py

It runs the real `S3ObjectStore`, `SqsQueue` and `SesSender` from platform_common against the endpoint: put, head, read back,
presign, delete; send and receive one queue message; a message that fails twice moving to the dead-letter queue (the redrive
our jobs, mail and render queues rely on); send one mail; a Parameter Store SecureString read through platform_common; and a
Cognito sign-up and sign-in through the app's own CognitoAuthProvider, with the access-token claims the API reads. It refuses
any endpoint that is not on this computer, so it can never reach real AWS or cost anything. It reports what each step did and
exits 1 if any step failed.
"""

import base64
import json
import os
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]

LOCAL = {"127.0.0.1", "localhost", "::1"}


def main() -> int:
    endpoint = os.environ.get("AWS_ENDPOINT_URL", "")
    if urlparse(endpoint).hostname not in LOCAL:
        print(
            "Set AWS_ENDPOINT_URL to the emulator on this computer (for example https://127.0.0.1:9297). Refusing to continue."
        )
        return 2
    import boto3

    from platform_common.aws import S3ObjectStore, SesSender, SqsQueue, client_config
    from platform_common.storage import key_for

    failures = []

    def step(name, fn):
        try:
            print(f"ok    {name}: {fn()}")
        except Exception as exc:  # noqa: BLE001 (a smoke test reports every failure, it does not stop at the first)
            failures.append(name)
            print(f"FAIL  {name}: {type(exc).__name__}: {exc}")

    cfg = client_config()
    s3 = boto3.client(
        "s3", config=client_config(s3={"addressing_style": "path"})
    )  # emulators rarely serve bucket subdomains
    bucket, business = "smoke-" + uuid.uuid4().hex[:8], uuid.uuid4()
    key = key_for(business, "exports", uuid.uuid4(), "smoke.json")
    store = S3ObjectStore(bucket, client=s3)
    step(
        "s3 create bucket",
        lambda: s3.create_bucket(
            Bucket=bucket,
            CreateBucketConfiguration={"LocationConstraint": os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")},
        )["ResponseMetadata"]["HTTPStatusCode"],
    )
    step(
        "s3 put and head",
        lambda: (store.put(business, key, b'{"a":1}', "application/json"), store.head(business, key))[1],
    )
    step("s3 read back", lambda: store.get_bytes(business, key))
    step("s3 presign get", lambda: store.presign_get(business, key, download_name="smoke.json")[:60] + "...")
    step(
        "s3 presign post",
        lambda: sorted(store.presign_post(business, key, max_bytes=1000, content_type="application/json").fields)[:3],
    )
    step("s3 delete", lambda: (store.delete(business, key), store.head(business, key))[1])
    sqs = boto3.client("sqs", config=cfg)
    url = {}
    step(
        "sqs create queue",
        lambda: url.setdefault("u", sqs.create_queue(QueueName="smoke-" + uuid.uuid4().hex[:8])["QueueUrl"]),
    )
    step(
        "sqs send and receive",
        lambda: (
            SqsQueue(url["u"], client=sqs).send({"job": "x"}),
            sqs.receive_message(QueueUrl=url["u"], WaitTimeSeconds=1)["Messages"][0]["Body"],
        )[1],
    )
    # Redrive (TD-3, HLD §7): after max receives without a delete, SQS moves the message to the DLQ.
    q = {}

    def redrive():
        q["dlq"] = sqs.create_queue(QueueName="smoke-dlq-" + uuid.uuid4().hex[:8])["QueueUrl"]
        dlq_arn = sqs.get_queue_attributes(QueueUrl=q["dlq"], AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        policy = json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "2"})
        q["main"] = sqs.create_queue(
            QueueName="smoke-main-" + uuid.uuid4().hex[:8],
            Attributes={"VisibilityTimeout": "1", "RedrivePolicy": policy},
        )["QueueUrl"]
        SqsQueue(q["main"], client=sqs).send({"job": "fails"})
        receives = 0
        for _ in range(6):  # each receive without a delete is one failed try
            got = sqs.receive_message(QueueUrl=q["main"], WaitTimeSeconds=1).get("Messages", [])
            receives += len(got)
            time.sleep(1.2)  # let the visibility timeout lapse
        moved = sqs.receive_message(QueueUrl=q["dlq"], WaitTimeSeconds=2).get("Messages", [])
        if not moved:
            raise AssertionError(f"nothing in the DLQ after {receives} receives")
        return f"{receives} receives on the main queue, then in the DLQ: {moved[0]['Body']}"

    step("sqs redrive to dead-letter queue", redrive)
    ssm = boto3.client("ssm", config=cfg)
    param = f"/smoke-{uuid.uuid4().hex[:8]}/app/code-hmac-key"

    def parameter():
        from platform_common import aws as platform_aws

        ssm.put_parameter(Name=param, Value="smoke-secret-value", Type="SecureString")
        value = platform_aws.get_parameter(param)  # the call secrets.py makes on Lambda
        if value != "smoke-secret-value":
            raise AssertionError(f"read back {value!r}")
        return "SecureString written and read back decrypted"

    step("ssm SecureString read", parameter)
    _cognito(boto3.client("cognito-idp", config=cfg), step)
    ses = boto3.client("sesv2", config=cfg)

    def verified(address: str) -> str:
        """Create the identity (once) and wait for it to verify. A new identity is PENDING until its owner confirms;
        the emulator confirms it after a few seconds. A new SES account is in the sandbox and sends only between
        verified addresses, and the emulator enforces that too, so the recipient is verified as well."""
        try:
            ses.create_email_identity(EmailIdentity=address)
        except ses.exceptions.AlreadyExistsException:
            pass
        for _ in range(30):
            status = ses.get_email_identity(EmailIdentity=address)["VerificationStatus"]
            if status == "SUCCESS":
                return status
            time.sleep(1)
        raise AssertionError(f"{address} still {status} after 30 s")

    step("ses verify sender", lambda: verified("no-reply@example.test"))
    step("ses verify recipient (sandbox rule)", lambda: verified("someone@example.test"))
    step(
        "ses send",
        lambda: SesSender("no-reply@example.test", client=ses).send("someone@example.test", "Smoke", "Hello"),
    )
    print("FAILED: " + ", ".join(failures) if failures else "all steps passed")
    return 1 if failures else 0


def _claims(token: str) -> dict:
    """The JWT's payload, unverified: the signature check is the API's, against the pool's keys."""
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def _cognito(idp, step) -> None:
    """A pool shaped like infra/modules/auth, then the calls CognitoAuthProvider makes for sign-up and sign-in."""
    sys.path[:0] = [str(ROOT / "app" / "src")]
    from app.modules.identity.cognito import CognitoAuthProvider

    ids = {}

    def pool():
        ids["pool"] = idp.create_user_pool(
            PoolName="smoke-" + uuid.uuid4().hex[:8],
            UsernameAttributes=["email"],
            AutoVerifiedAttributes=["email"],
            Policies={
                "PasswordPolicy": {
                    "MinimumLength": 10,
                    "RequireLowercase": True,
                    "RequireUppercase": True,
                    "RequireNumbers": True,
                    "RequireSymbols": False,
                }
            },
        )["UserPool"]["Id"]
        ids["client"] = idp.create_user_pool_client(
            UserPoolId=ids["pool"],
            ClientName="smoke",
            ExplicitAuthFlows=["ALLOW_ADMIN_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"],
            PreventUserExistenceErrors="ENABLED",
            AccessTokenValidity=5,
            IdTokenValidity=5,
            TokenValidityUnits={"AccessToken": "minutes", "IdToken": "minutes"},
        )["UserPoolClient"]["ClientId"]
        return f"pool {ids['pool']}, client created"

    step("cognito create pool and client", pool)
    if "client" not in ids:
        return
    region = os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
    provider = CognitoAuthProvider(
        idp, ids["pool"], ids["client"], f"https://cognito-idp.{region}.amazonaws.com/{ids['pool']}"
    )
    email, password = f"smoke-{uuid.uuid4().hex[:8]}@example.test", "Smoke-pass-" + uuid.uuid4().hex[:8] + "A1"
    tokens = {}
    step("cognito sign-up (AdminCreateUser)", lambda: ids.setdefault("sub", provider.create_user(email, password)))
    step(
        "cognito sign-in (AdminInitiateAuth)",
        lambda: tokens.setdefault("first", provider.initiate_auth(email, password)).expires_in,
    )

    def claims():
        c = _claims(tokens["first"].access_token)
        missing = [k for k in ("sub", "token_use", "client_id", "origin_jti", "jti", "exp") if k not in c]
        if missing or c.get("token_use") != "access" or c.get("client_id") != ids["client"]:
            raise AssertionError(f"claims {sorted(c)}; missing {missing}")
        return "sub, token_use=access, client_id, origin_jti, jti, exp present"

    step("cognito access-token claims the API reads", claims)
    step("cognito refresh (REFRESH_TOKEN_AUTH)", lambda: provider.refresh(tokens["first"].refresh_token).expires_in)
    step("cognito global sign-out", lambda: provider.global_sign_out(ids.get("sub", email)) or "signed out")


if __name__ == "__main__":
    sys.exit(main())
