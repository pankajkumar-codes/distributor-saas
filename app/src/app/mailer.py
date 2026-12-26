"""The mailer Lambda (HLD §4, §7): outside the VPC, with no database, sending only
through SES from our verified domain.

It consumes the SQS mail queue that QueueMailer fills after a request commits. Each
message is rendered from its template (platform_common.mail_templates) and sent as
multipart email: a branded HTML part and a plain-text part (#676). A message that fails is reported in the partial batch response, so only it
comes back; after five receives SQS moves it to the mail DLQ, which keeps it an hour
and raises an alarm.

Until our own domain has mailboxes (OWN_MAILBOXES=1, set with its MX records), mail to it (support@, admin@) is not
sent: it could only bounce, and bounces count against our SES sending. It is logged and dropped, not failed.

Logs carry the template name, message IDs and, for an AWS error, its error code (such as
AccessDeniedException or MessageRejected, #665): never the address, the parameters or an
exception's text, which can quote either (RM2-28).
"""

import json
import logging
import os
from functools import cache

from platform_common.mail_templates import render_email

logger = logging.getLogger()
logger.setLevel(logging.INFO)


@cache
def _sender():
    domain = os.environ.get("MAIL_FROM_DOMAIN")
    if not domain:
        raise RuntimeError("MAIL_FROM_DOMAIN is not set: no SES identity yet")
    from platform_common.aws import SesSender

    return SesSender(f"no-reply@{domain}")


def _no_mailbox_yet(to: str) -> bool:
    domain = os.environ.get("MAIL_FROM_DOMAIN", "").lower()
    return bool(domain) and os.environ.get("OWN_MAILBOXES") != "1" and to.strip().lower().endswith("@" + domain)


def _aws_code(e: Exception) -> str:
    """The AWS error code of a botocore ClientError, e.g. " (AccessDeniedException)"; empty otherwise.
    Only the code: the message text can quote the address."""
    code = getattr(e, "response", {}).get("Error", {}).get("Code") if isinstance(getattr(e, "response", None), dict) else None
    return f" ({code})" if isinstance(code, str) and code.isidentifier() else ""


def handler(event, context):  # noqa: ARG001
    failures = []
    for record in event.get("Records", []):
        message_id = record.get("messageId")
        try:
            message = json.loads(record["body"])
            template, to = message["template"], message["to"]
            if _no_mailbox_yet(to):
                logger.warning("not sent %s, message %s: our own domain has no mailboxes yet", template, message_id)
                continue
            mail = render_email(template, message["params"])
            ses_id = _sender().send(to, mail.subject, mail.text, mail.html)
            logger.info("sent %s, message %s, SES %s", template, message_id, ses_id)
        except Exception as e:  # noqa: BLE001 (any failure goes back to the queue)
            logger.error("could not send message %s: %s%s", message_id, type(e).__name__, _aws_code(e))
            failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures}
