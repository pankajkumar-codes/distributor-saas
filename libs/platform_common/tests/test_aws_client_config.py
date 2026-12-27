"""Every client platform_common.aws builds gets the one client_config(): 2 s connect, 5 s
read, standard retries with 3 attempts in all. boto3 and botocore are stand-ins that
record what they were given, so this runs without either installed, as the other
platform_common tests do."""

import sys
import types

import pytest


@pytest.fixture()
def aws(monkeypatch):
    for name in ("AWS_REGION", "AWS_DEFAULT_REGION", "AWS_ENDPOINT_URL"):
        monkeypatch.delenv(name, raising=False)
    built = []

    class Config:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class Client:
        def get_parameter(self, **kwargs):
            return {"Parameter": {"Value": "v"}}

    boto3 = types.ModuleType("boto3")
    boto3.client = lambda service, **kwargs: built.append((service, kwargs)) or Client()
    botocore = types.ModuleType("botocore")
    botocore_config = types.ModuleType("botocore.config")
    botocore_config.Config = Config
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "botocore", botocore)
    monkeypatch.setitem(sys.modules, "botocore.config", botocore_config)
    monkeypatch.delitem(sys.modules, "platform_common.aws", raising=False)
    import platform_common.aws as module

    yield module, built
    monkeypatch.delitem(sys.modules, "platform_common.aws")


EXPECTED = {"region_name": "ap-south-1", "connect_timeout": 2, "read_timeout": 5, "retries": {"mode": "standard", "total_max_attempts": 3}}


def test_every_client_gets_the_shared_config(aws):
    module, built = aws
    module.SqsQueue("https://sqs.example/q")
    module.S3ObjectStore("bucket")
    module.SesSender("no-reply@example.test")
    module.cognito_client()
    assert module.get_parameter("/x") == "v"
    assert [s for s, _ in built] == ["sqs", "s3", "sesv2", "cognito-idp", "ssm"]
    for service, kwargs in built:
        want = {**EXPECTED, "s3": {"addressing_style": "virtual"}} if service == "s3" else EXPECTED
        assert kwargs["config"].kwargs == want, service


def test_every_client_is_pinned_to_the_configured_indian_region(aws, monkeypatch):
    module, built = aws
    monkeypatch.setenv("AWS_REGION", "ap-south-2")
    module.cognito_client()
    module.bedrock_client()
    assert [(s, k["config"].kwargs["region_name"]) for s, k in built] == [("cognito-idp", "ap-south-2"), ("bedrock-runtime", "ap-south-2")]


@pytest.mark.parametrize("name", ["AWS_REGION", "AWS_DEFAULT_REGION"])
def test_a_region_outside_india_stops_client_building(aws, monkeypatch, name):
    module, built = aws
    monkeypatch.setenv(name, "eu-west-1")
    with pytest.raises(Exception, match="stays in"):
        module.cognito_client()
    with pytest.raises(Exception, match="stays in"):
        module.SqsQueue("https://sqs.example/q")
    assert built == []


def test_an_endpoint_override_must_be_this_computer_or_an_indian_host(aws, monkeypatch):
    module, built = aws
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://127.0.0.1:9297")
    module.cognito_client()
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://sqs.ap-south-1.amazonaws.com")
    module.cognito_client()
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://sqs.us-east-1.amazonaws.com")
    with pytest.raises(Exception, match="points outside India"):
        module.cognito_client()
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://example.com")
    with pytest.raises(Exception, match="points outside India"):
        module.cognito_client()
    assert len(built) == 2


def test_a_client_passed_in_is_used_as_is(aws):
    module, built = aws
    client = object()
    assert module.SqsQueue("q", client=client).client is client
    assert module.S3ObjectStore("b", client=client).client is client
    assert module.SesSender("a@example.test", client=client).client is client
    assert built == []


def test_the_module_loads_without_botocore(monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", types.ModuleType("boto3"))
    monkeypatch.setitem(sys.modules, "botocore", None)  # import botocore now raises
    monkeypatch.delitem(sys.modules, "platform_common.aws", raising=False)
    import platform_common.aws  # noqa: F401

    monkeypatch.delitem(sys.modules, "platform_common.aws")


def test_the_bill_reader_waits_long_enough_for_a_reply_and_retries_once(aws):
    """#851: Converse returns only after the whole reply is written, far past the shared 5 s read timeout."""
    module, built = aws
    module.bedrock_client()
    ((service, kwargs),) = built
    assert service == "bedrock-runtime"
    assert kwargs["config"].kwargs == {**EXPECTED, "read_timeout": 120, "retries": {"mode": "standard", "total_max_attempts": 2}}
