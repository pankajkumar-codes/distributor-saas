"""The worker Lambda (TD-3, LLD-0 §3.7): the jobs queue, and the outbox sweep.

`handler` takes either an SQS batch, whose `job.run` messages it hands to
platform_common.jobs, or an EventBridge event: the 1-minute outbox sweep, the daily due-date reminders (#616), or the daily
account closures (#699: the 7-day reminder and the day-30 erase). A
message that should be retried is reported in the partial batch response, so only that
message comes back; SQS moves it to the DLQ after five receives.

Job handlers are registered by the modules that own them; importing app.api loads
every module, so the worker sees the same handlers as the API.
"""

import json
import logging
import uuid

import app.api  # noqa: F401 (registers modules, their job handlers, the resolver and the runtime)
from app.account import closure as account_closure
from app.modules.filing import interface as filing
from app.modules.identity.api_team import app_origin
from app.modules.identity.providers import mailer
from platform_common import jobs, outbox
from platform_common.clock import get_clock
from platform_common.storage import get_store

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _lease_seconds(context) -> int:
    """HLD §7: the lease is this invocation's timeout plus a minute."""
    remaining_ms = getattr(context, "get_remaining_time_in_millis", None)
    if remaining_ms is None:
        return jobs.DEFAULT_LEASE_SECONDS
    return int(remaining_ms() / 1000) + 60


def sqs_handler(event, context):
    failures = []
    lease = _lease_seconds(context)
    for record in event.get("Records", []):
        try:
            outcome = jobs.handle_message(json.loads(record["body"]), lease_seconds=lease)
            logger.info("message %s: %s", record.get("messageId"), outcome)
            if outcome == jobs.RETRY:
                failures.append({"itemIdentifier": record["messageId"]})
        except Exception:
            logger.exception("could not process message %s", record.get("messageId"))
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def handler(event, context):
    if "Records" in event:
        return sqs_handler(event, context)
    if event.get("task") == "sweep_outbox":
        return {"resent": outbox.sweep()}
    if event.get("task") == "due_reminders":  # daily, 09:00 IST (issue #616); off until its refdata switch is on
        return filing.run_due_reminders(mailer(), get_clock().today(), app_origin(), f"due-reminders-{uuid.uuid4()}")
    if event.get("task") == "account_closures":  # daily, 10:00 IST (issue #699): reminders and day-30 erasure
        clock = get_clock()
        return account_closure.run_daily(mailer(), clock.now(), clock.today(), f"account-closures-{uuid.uuid4()}")
    if event.get("task") == "annual_file_cleanup":  # daily, 09:30 IST (issue #706); does nothing while its switches are off
        return filing.run_annual_file_cleanup(mailer(), get_store(), get_clock().today(), app_origin(),
                                              f"annual-file-cleanup-{uuid.uuid4()}")
    raise ValueError(f"unknown worker event {sorted(event)!r}")
