from app.worker import handler, sqs_handler
from platform_common import jobs


def test_unparseable_and_unknown_messages_go_back_to_the_queue(monkeypatch):
    seen = []

    def fake_handle(body, lease_seconds):
        seen.append((body["job_id"], lease_seconds))
        return {"a": jobs.DONE, "b": jobs.SKIPPED, "c": jobs.RETRY}[body["job_id"]]

    event = {"Records": [
        {"messageId": "1", "body": '{"type": "invoice.finalized"}'},
        {"messageId": "2", "body": "not json"},
    ]}
    assert sqs_handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "1"}, {"itemIdentifier": "2"}]}

    monkeypatch.setattr(jobs, "handle_message", fake_handle)
    event = {"Records": [{"messageId": m, "body": f'{{"type": "job.run", "job_id": "{m}"}}'} for m in "abc"]}

    class Context:
        def get_remaining_time_in_millis(self):
            return 900_000

    # Only the job that asked to be retried comes back; the lease is the timeout + 1 minute.
    assert handler(event, Context()) == {"batchItemFailures": [{"itemIdentifier": "c"}]}
    assert {lease for _, lease in seen} == {960}


def test_the_sweep_event_sweeps_the_outbox(monkeypatch):
    from platform_common import outbox

    monkeypatch.setattr(outbox, "sweep", lambda: 2)
    monkeypatch.setattr(jobs, "resend", lambda: 3)
    assert handler({"task": "sweep_outbox"}, None) == {"resent": 2, "jobs_resent": 3}


def test_the_account_closures_event_runs_the_daily_task(monkeypatch):
    """Issue #699 part 3: the 7-day reminder and the day-30 erase."""
    from app import worker

    seen = []
    monkeypatch.setattr(worker, "mailer", lambda: "mail")
    monkeypatch.setattr(worker.account_closure, "run_daily",
                        lambda mail, now, today, rid: seen.append((mail, rid)) or {"enabled": False})
    assert handler({"task": "account_closures"}, None) == {"enabled": False}
    assert seen[0][0] == "mail" and seen[0][1].startswith("account-closures-")


def _record(receives: int = 1) -> dict:
    return {"messageId": "m", "receiptHandle": "r", "attributes": {"ApproximateReceiveCount": str(receives)},
            "body": '{"type": "job.run", "job_id": "x"}'}


def test_a_failed_message_comes_back_in_seconds_and_later_each_time(monkeypatch, caplog):  # #945
    """What held 19 files up for 16 minutes: the worker answered "retry" and the message waited out the queue's timeout."""
    from platform_common.queue import FakeQueue, set_queue

    queue = FakeQueue()
    set_queue(queue)
    try:
        monkeypatch.setattr(jobs, "handle_message", lambda body, lease_seconds: jobs.RETRY)
        for n in (1, 2, 3, 4, 5):
            assert sqs_handler({"Records": [_record(n)]}, None) == {"batchItemFailures": [{"itemIdentifier": "m"}]}
        assert queue.retries == [("r", 20), ("r", 60), ("r", 180), ("r", 540), ("r", 540)]
        queue.retries.clear()

        def no_connection(body, lease_seconds):
            raise ConnectionError("the database did not answer")

        monkeypatch.setattr(jobs, "handle_message", no_connection)
        assert sqs_handler({"Records": [_record()]}, None) == {"batchItemFailures": [{"itemIdentifier": "m"}]}
        assert queue.retries == [("r", 20)] and "ConnectionError" in caplog.text and "next try in 20 s" in caplog.text
    finally:
        set_queue(None)


def test_a_queue_that_cannot_be_told_still_gives_the_message_back(monkeypatch):
    monkeypatch.setattr(jobs, "handle_message", lambda body, lease_seconds: jobs.RETRY)
    assert sqs_handler({"Records": [_record()]}, None) == {"batchItemFailures": [{"itemIdentifier": "m"}]}  # no queue set


def test_a_job_that_is_done_is_not_sent_back(monkeypatch):
    monkeypatch.setattr(jobs, "handle_message", lambda body, lease_seconds: jobs.DONE)
    assert sqs_handler({"Records": [_record()]}, None) == {"batchItemFailures": []}
