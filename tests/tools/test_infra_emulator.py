"""The emulator root (infra/envs/emulator, D-075) must never reach real AWS, and the emulator switch must never be
on in staging or prod. Read as text, like test_infra_areas."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EMULATOR = (ROOT / "infra/envs/emulator/main.tf").read_text()


def _provider_block() -> str:
    start = EMULATOR.index('provider "aws" {')
    return EMULATOR[start : EMULATOR.index("\n}\n", start)]


def test_every_endpoint_is_the_local_emulator():
    endpoints = re.search(r"endpoints \{(.*?)\n  \}", _provider_block(), re.S).group(1)
    pairs = re.findall(r"^\s*(\w+)\s*=\s*(\S+)\s*$", endpoints, re.M)
    assert len(pairs) >= 15
    assert all(value == "var.endpoint" for _, value in pairs), pairs


def test_every_service_the_stack_creates_has_an_endpoint():
    """A resource type with no endpoint override would be sent to real AWS (and refused with the dummy keys)."""
    endpoints = set(re.findall(r"^\s*(\w+)\s*=\s*var\.endpoint", _provider_block(), re.M))
    prefix_to_endpoint = {
        "apigatewayv2": "apigatewayv2",
        "budgets": "budgets",
        "cloudfront": "cloudfront",
        "cloudwatch_event": "events",
        "cloudwatch_log": "logs",
        "cloudwatch_metric": "cloudwatch",
        "cognito": "cognitoidp",
        "db": "rds",
        "iam": "iam",
        "kms": "kms",
        "lambda": "lambda",
        "s3": "s3",
        "security_group": "ec2",
        "route_table": "ec2",
        "subnet": "ec2",
        "vpc": "ec2",
        "sesv2": "sesv2",
        "sns": "sns",
        "sqs": "sqs",
        "ssm": "ssm",
        "caller_identity": "sts",
        "availability_zones": "ec2",
        "region": None,  # no API call
    }
    # infra/modules/domain (D-148) is called by infra/envs/prod only, never by the stack the emulator applies.
    stack = (ROOT / "infra/modules/stack/main.tf").read_text()
    assert not re.search(r'source\s*=\s*"[./]*(modules/)?domain"', EMULATOR + stack)
    tf = "\n".join(p.read_text() for p in (ROOT / "infra/modules").rglob("*.tf") if p.parent.name != "domain")
    types = set(re.findall(r'^(?:resource|data) "aws_(\w+)"', tf, re.M))
    for t in sorted(types):
        prefix = next((p for p in sorted(prefix_to_endpoint, key=len, reverse=True) if t.startswith(p)), None)
        assert prefix is not None, f"aws_{t}: add its endpoint to infra/envs/emulator and to this map"
        needed = prefix_to_endpoint[prefix]
        assert needed is None or needed in endpoints, f"aws_{t} needs the {needed} endpoint in infra/envs/emulator"


def test_dummy_keys_and_a_local_endpoint_only():
    block = _provider_block()
    assert 'access_key = "test"' in block and 'secret_key = "test"' in block
    assert re.search(r'region\s*=\s*"ap-south-1"', block)
    assert "127\\\\.0\\\\.0\\\\.1|localhost" in EMULATOR  # the endpoint validation
    assert "backend" not in EMULATOR  # local state only, never the staging state bucket


def test_staging_and_prod_never_turn_the_emulator_switch_on():
    for env in ("staging", "prod"):
        assert not re.search(r"\bemulator\s*=", (ROOT / f"infra/envs/{env}/main.tf").read_text()), env
    assert re.search(r'variable "emulator" \{[^}]*default\s*=\s*false', (ROOT / "infra/modules/stack/main.tf").read_text())
