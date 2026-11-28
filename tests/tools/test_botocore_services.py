"""app.zip keeps only the botocore models in scripts/trim_botocore.py (issue #558). A client for any other service
would fail on Lambda with UnknownServiceError, so every service the code names must be in that list."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("trim_botocore", ROOT / "scripts" / "trim_botocore.py")
trim_botocore = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trim_botocore)

CLIENT = re.compile(r"""\.client\(\s*["']([a-z0-9-]+)["']""")


def _named_services() -> set[str]:
    found = set()
    for base in ("app/src", "libs/platform_common/platform_common"):
        for path in (ROOT / base).rglob("*.py"):
            if "tests" in path.parts:
                continue
            found |= set(CLIENT.findall(path.read_text(encoding="utf-8")))
    return found


def test_every_client_the_app_builds_keeps_its_model():
    named = _named_services()
    assert {"s3", "sqs", "sesv2", "ssm", "cognito-idp", "rds"} <= named  # the scan still sees the known ones
    assert named <= trim_botocore.SERVICES, f"add {sorted(named - trim_botocore.SERVICES)} to scripts/trim_botocore.py"


def test_the_build_trims_and_checks_the_size():
    script = (ROOT / "scripts" / "build_lambda.sh").read_text()
    assert "trim_botocore.py" in script
    assert "MAX_ZIP_BYTES" in script and "manylinux_2_28_aarch64" in script
