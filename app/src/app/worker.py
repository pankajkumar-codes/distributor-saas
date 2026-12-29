"""The worker Lambda (TD-3, LLD-0 §3.7): the jobs queue, and the outbox sweep.

`handler` takes either an SQS batch, whose `job.run` messages it hands to
platform_common.jobs, or an EventBridge event: the 1-minute sweep (unsent outbox rows, and jobs still waiting, #945), the daily due-date reminders (#616), or the daily
account closures (#699: the 7-day reminder and the day-30 erase). A
message that should be retried is reported in the partial batch response, so only that
message comes back; SQS moves it to the DLQ after five receives. It comes back in seconds
(`RETRY_AFTER`), not after the queue's 16-minute visibility timeout (#945).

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
from platform_common.queue import get_queue
from platform_common.storage import get_store

logger = logging.getLogger()
logger.setLevel(logging.INFO)


RETRY_AFTER = (20, 60, 180, 540)  # seconds before the second, third, fourth and fifth try


def _come_back_soon(record: dict, why: str) -> None:
    """Best effort: if the queue can't be told, the message still comes back after the visibility timeout."""
    tries = int(record.get("attributes", {}).get("ApproximateReceiveCount", 1))
    seconds = RETRY_AFTER[min(tries, len(RETRY_AFTER)) - 1]
    logger.warning("message %s failed on try %d (%s); next try in %d s", record.get("messageId"), tries, why, seconds)
    if not record.get("receiptHandle"):
        return
    try:
        get_queue().retry_in(record["receiptHandle"], seconds)
    except Exception:
        logger.exception("could not shorten the wait of message %s", record.get("messageId"))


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
                _come_back_soon(record, "the job failed")
                failures.append({"itemIdentifier": record["messageId"]})
        except Exception as exc:
            logger.exception("could not process message %s", record.get("messageId"))
            _come_back_soon(record, type(exc).__name__)
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def handler(event, context):
    if "Records" in event:
        return sqs_handler(event, context)
    if event.get("task") == "sweep_outbox":
        return {"resent": outbox.sweep(), "jobs_resent": jobs.resend()}
    if event.get("task") == "due_reminders":  # daily, 09:00 IST (issue #616); off until its refdata switch is on
        return filing.run_due_reminders(mailer(), get_clock().today(), app_origin(), f"due-reminders-{uuid.uuid4()}")
    if event.get("task") == "account_closures":  # daily, 10:00 IST (issue #699): reminders and day-30 erasure
        clock = get_clock()
        return account_closure.run_daily(mailer(), clock.now(), clock.today(), f"account-closures-{uuid.uuid4()}")
    if event.get("task") == "annual_file_cleanup":  # daily, 09:30 IST (issue #706); does nothing while its switches are off
        return filing.run_annual_file_cleanup(mailer(), get_store(), get_clock().today(), app_origin(),
                                              f"annual-file-cleanup-{uuid.uuid4()}")
    raise ValueError(f"unknown worker event {sorted(event)!r}")
