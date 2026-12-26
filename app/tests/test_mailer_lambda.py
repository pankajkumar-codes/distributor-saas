"""The mailer Lambda (HLD §4, §7): renders, sends through SES, and logs no address,
code or exception text (RM2-28). SES is a stand-in here; nothing is sent."""

import json
import logging

import pytest

from app import mailer


class FakeSes:
    def __init__(self, fail_for=()):
        self.sent, self.fail_for = [], set(fail_for)

    def send(self, to, subject, body, html=None):
        if to in self.fail_for:
            raise RuntimeError(f"Email address is not verified: {to}")
        self.sent.append((to, subject, body, html))
        return f"ses-{len(self.sent)}"


def record(message_id, template, to, params):
    return {"messageId": message_id, "body": json.dumps({"template": template, "to": to, "params": params})}


@pytest.fixture()
def ses(monkeypatch):
    fake = FakeSes(fail_for={"bounce@example.com"})
    monkeypatch.setattr(mailer, "_sender", lambda: fake)
    return fake


def test_messages_are_sent_and_failures_come_back_alone(ses, caplog):
    caplog.set_level(logging.INFO)
    event = {"Records": [
        record("m1", "signup_code", "a@example.com", {"code": "042424"}),
        record("m2", "signup_code", "bounce@example.com", {"code": "135791"}),
        record("m3", "no_such_template", "c@example.com", {}),
        {"messageId": "m4", "body": "not json"},
    ]}
    assert mailer.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": m} for m in ("m2", "m3", "m4")]}
    assert [(to, subject) for to, subject, _, _ in ses.sent] == [("a@example.com", "Your Kartaa sign-up code")]
    assert "042424" in ses.sent[0][2]  # the plain-text part
    assert "042424" in ses.sent[0][3] and ses.sent[0][3].startswith("<!DOCTYPE html>")  # and the branded HTML part (#676)
    logged = caplog.text
    for secret in ("042424", "135791", "a@example.com", "bounce@example.com", "not verified"):
        assert secret not in logged
    assert "signup_code" in logged and "RuntimeError" in logged


@pytest.mark.parametrize(("ready", "sent"), [(None, ["a@example.com"]), ("0", ["a@example.com"]), ("1", ["support@ours.example", "a@example.com"])])
def test_mail_to_our_own_domain_waits_for_its_mailboxes(ses, monkeypatch, caplog, ready, sent):
    monkeypatch.setenv("MAIL_FROM_DOMAIN", "ours.example")
    monkeypatch.setenv("OWN_MAILBOXES", ready) if ready else monkeypatch.delenv("OWN_MAILBOXES", raising=False)
    event = {"Records": [record("m1", "password_changed", "support@ours.example", {}), record("m2", "password_changed", "a@example.com", {})]}
    assert mailer.handler(event, None) == {"batchItemFailures": []}  # dropped, not retried: no dead letter, no alarm
    assert [to for to, *_ in ses.sent] == sent
    assert "support@" not in caplog.text


def test_without_a_mail_domain_every_message_goes_back(monkeypatch):
    monkeypatch.delenv("MAIL_FROM_DOMAIN", raising=False)
    mailer._sender.cache_clear()
    event = {"Records": [record("m1", "password_changed", "a@example.com", {})]}
    assert mailer.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "m1"}]}


class AwsError(Exception):
    """Shaped like botocore's ClientError: the code is safe to log, the message is not."""

    def __init__(self, code, message):
        super().__init__(message)
        self.response = {"Error": {"Code": code, "Message": message}}


def test_an_aws_error_logs_its_code_but_not_its_message(monkeypatch, caplog):
    class Refusing:
        def send(self, to, subject, body, html=None):
            raise AwsError("AccessDeniedException", f"not authorized to send to {to}")

    monkeypatch.setattr(mailer, "_sender", lambda: Refusing())
    caplog.set_level(logging.INFO)
    event = {"Records": [record("m1", "signup_code", "a@example.com", {"code": "042424"})]}
    assert mailer.handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "m1"}]}
    assert "AwsError (AccessDeniedException)" in caplog.text
    for secret in ("a@example.com", "042424", "not authorized"):
        assert secret not in caplog.text


def test_an_odd_error_code_is_not_logged(monkeypatch, caplog):
    class Odd:
        def send(self, to, subject, body, html=None):
            raise AwsError("bad code with a@example.com", "x")

    monkeypatch.setattr(mailer, "_sender", lambda: Odd())
    caplog.set_level(logging.INFO)
    mailer.handler({"Records": [record("m1", "signup_code", "a@example.com", {"code": "1"})]}, None)
    assert "a@example.com" not in caplog.text and "AwsError" in caplog.text
