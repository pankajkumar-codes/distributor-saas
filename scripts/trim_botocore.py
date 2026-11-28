"""Keeps only the botocore API models app.zip needs (issue #558), then proves every kept client still builds.

botocore ships the models of every AWS service (436, about 15 MB of the 43 MB app.zip). The app calls the services in
SERVICES only: boto3 may be imported in platform_common/aws.py and platform_common/db.py alone (ruff TID251), and
tests/tools/test_botocore_services.py fails when code there names a service not listed here. botocore itself stays
pinned in the zip (app/pyproject.toml); we do not fall back on the runtime's copy.

    python3 scripts/trim_botocore.py <unpacked package dir>
"""

import shutil
import sys
from pathlib import Path

# Every boto3 client the app builds, plus sts (credential and account lookups inside botocore).
SERVICES = {
    "bedrock-runtime",  # the D2 PDF reader (platform_common.aws)
    "cognito-idp",  # identity/cognito.py, client built in platform_common.aws
    "rds",  # IAM database tokens (platform_common.db)
    "s3",
    "sesv2",
    "sqs",
    "ssm",
    "sts",
}


def trim(package: Path) -> int:
    data = package / "botocore" / "data"
    if not data.is_dir():
        raise SystemExit(f"{data} not found: is botocore in the package?")
    missing = sorted(s for s in SERVICES if not (data / s).is_dir())
    if missing:
        raise SystemExit(f"botocore has no model for {missing}: check SERVICES against the pinned boto3")
    removed = 0
    for child in data.iterdir():
        if child.is_dir() and child.name not in SERVICES:
            shutil.rmtree(child)
            removed += 1
    return removed


def check(package: Path) -> None:
    """Build every kept client from the trimmed copy (pure Python, so it runs on the build machine)."""
    sys.path.insert(0, str(package))
    import boto3

    if not boto3.__file__.startswith(str(package)):
        raise SystemExit(f"checked the wrong boto3: {boto3.__file__}")
    session = boto3.session.Session(region_name="ap-south-1", aws_access_key_id="x", aws_secret_access_key="x")
    for service in sorted(SERVICES):
        session.client(service)


def main() -> int:
    package = Path(sys.argv[1]).resolve()
    removed = trim(package)
    check(package)
    print(f"botocore: kept {len(SERVICES)} service models, removed {removed}; every kept client builds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
