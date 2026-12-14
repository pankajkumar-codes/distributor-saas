"""The retention Lambda's Terraform (LLD-6 L6-5, D-041), read as text like
test_infra_areas: only the retention function logs in as app_retention, and its schedules
stay disabled until Pankaj's staging decision and a dry run there."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STACK = (ROOT / "infra" / "modules" / "stack" / "main.tf").read_text()


def _schedule(key):
    block = re.search(r"^\s*schedules = \{\n(.*?)\n\s*\}\n", STACK, re.M | re.S).group(1)
    m = re.search(rf"^\s*{re.escape(key)}\s*=\s*\{{(.*)\}}", block, re.M)
    assert m, f"schedule {key} not found"
    return m.group(1)


def test_purge_and_retention_schedules_are_disabled_and_target_the_retention_function():
    for key, task in (("purge", "purge_operational"), ("retention", "retention")):
        body = _schedule(key)
        assert re.search(r'target\s*=\s*"retention"', body), key
        assert re.search(rf'task\s*=\s*"{task}"', body), key
        assert re.search(r"enabled\s*=\s*false", body), f"{key} must stay disabled"


def test_the_annual_file_cleanup_runs_daily_on_the_worker_and_its_switch_ships_on():
    """#706: Pankaj asked for the deletion of uploaded files to stay switched on, after the annual return. The schedule
    and its own switch are on; the feature it depends on (filing.gstr9.enabled) shipped off and is on from #715."""
    import yaml

    body = _schedule("annual-file-cleanup")
    assert re.search(r'target\s*=\s*"worker"', body) and re.search(r'task\s*=\s*"annual_file_cleanup"', body)
    assert re.search(r"enabled\s*=\s*true", body)
    rows = yaml.safe_load((ROOT / "refdata" / "values" / "annual.yaml").read_text())
    value = {r["key"]: r["value"] for r in rows}  # the last row of a key wins: the latest dated one
    assert value["annual.uploads.delete.enabled"] == "true" and value["filing.gstr9.enabled"] == "true"
    history = [(str(r["valid_from"]), r["value"]) for r in rows if r["key"] == "filing.gstr9.enabled"]
    assert history == [("2026-12-14", "false"), ("2026-12-15", "true")]
    assert (value["annual.uploads.delete.grace_days"], value["annual.uploads.delete.final_warning_days"]) == ("30", "7")
    worker = (ROOT / "app" / "src" / "app" / "worker.py").read_text()
    assert 'event.get("task") == "annual_file_cleanup"' in worker


def test_only_the_retention_function_connects_as_app_retention():
    tf = "\n".join(p.read_text() for p in (ROOT / "infra").rglob("*.tf"))
    users = re.findall(r'db_user\s*=\s*"(app_retention)"', tf)
    assert len(users) == 1
    module = re.search(r'module "retention" \{(.*?)\n\}', STACK, re.S).group(1)
    assert re.search(r'db_user\s*=\s*"app_retention"', module)
    assert re.search(r'handler\s*=\s*"app.retention.handler"', module)


def test_raw_upload_keep_days_in_refdata_equals_the_bucket_lifecycle():
    """The database marks an upload's raw file gone after imports.upload.keep_days; the bucket's
    `uploads/` lifecycle rule really deletes it after upload_retention_days. If they drift, the page
    offers a file that is gone, or says a file is gone while it is still kept (TD-18, R1-M3).
    Change both together, and the CA's answer on the period moves both."""
    refdata = (ROOT / "refdata" / "values" / "imports.yaml").read_text()
    # Dated rows: the one with the latest valid_from is in force (D-158 added 730 after the first 90).
    rows = re.findall(r'- key: imports\.upload\.keep_days\n\s+value: "(\d+)"\n(?:\s+\S.*\n)*?\s+valid_from: (\d{4}-\d{2}-\d{2})', refdata)
    assert rows, "refdata imports.upload.keep_days not found"
    in_force = max(rows, key=lambda r: r[1])[0]
    storage = (ROOT / "infra" / "modules" / "storage" / "main.tf").read_text()
    t = re.search(r'variable "upload_retention_days" \{.*?default\s*=\s*(\d+)', storage, re.S)
    assert t, "upload_retention_days default not found"
    assert in_force == t.group(1), "refdata imports.upload.keep_days and Terraform upload_retention_days differ"
    # No file may go before the annual return due date for its year: uploaded 1 April at the earliest, GSTR-9 due
    # 31 December of the next year (rule 80(1)), 640 days later at most (#704).
    assert int(in_force) >= 640 + 90, "uploads must outlive the annual return due date by at least 90 days"
    # A tfvars example or env that overrides the variable would let them drift without this test seeing it.
    for tf in (ROOT / "infra").rglob("*"):
        if tf.is_file() and tf.suffix in (".tf", ".example", ".tfvars") and tf != ROOT / "infra" / "modules" / "storage" / "main.tf":
            assert "upload_retention_days" not in tf.read_text(), f"{tf} overrides upload_retention_days"


def test_due_reminders_and_account_closures_run_daily_on_the_worker_with_their_switches_on():
    """#715: each schedule is enabled in the same change as its refdata switch, so a closing is always erased on
    day 30 and reminders go out only while refdata allows them."""
    import yaml

    for key, task, area, switch in (("due-reminders", "due_reminders", "filing", "filing.due_reminders.enabled"),
                                    ("account-closures", "account_closures", "account", "account.closure.enabled")):
        body = _schedule(key)
        assert re.search(r'target\s*=\s*"worker"', body) and re.search(rf'task\s*=\s*"{task}"', body), key
        assert re.search(r"enabled\s*=\s*true", body), key
        rows = yaml.safe_load((ROOT / "refdata" / "values" / f"{area}.yaml").read_text())
        assert [r["value"] for r in rows if r["key"] == switch][-1] == "true", switch
