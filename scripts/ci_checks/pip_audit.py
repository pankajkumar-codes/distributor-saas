"""Runs pip-audit for CI with retries and a documented ignore list (#502, #509).

    python scripts/ci_checks/pip_audit.py

Audits the app's runtime set (scripts/ci_checks/python_pins.py --requirements, resolved with
its dependencies) and the renderer's hashed lock (read as it is). Lint fails only on a real
advisory that isn't ignored:

- A run that ends without a report (PyPI or the advisory service unreachable, a timeout) is
  retried, up to ATTEMPTS times with growing waits. If every try fails, the job fails and says so.
- `scripts/ci_checks/pip_audit_ignore.yaml` lists advisories to skip. Each entry needs an `id`,
  the `package`, a `reason` and an `expires` date no more than MAX_DAYS ahead. An expired entry
  fails the job, so an ignore is looked at again rather than forgotten. Add one only for an
  advisory with no fixed version, or one that can't reach our code, and say which in `reason`.
"""

import json
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
IGNORE_FILE = ROOT / "scripts/ci_checks/pip_audit_ignore.yaml"
ATTEMPTS = 3
WAITS = (15, 45)  # seconds before the second and third try
MAX_DAYS = 90
FIELDS = ("id", "package", "reason", "expires")


def load_ignores(path: Path = IGNORE_FILE, today: date | None = None) -> tuple[list[str], list[str]]:
    """(advisory ids to ignore, problems with the file)."""
    today = today or date.today()
    entries = yaml.safe_load(path.read_text()) if path.exists() else None
    entries = entries or []
    ids, problems = [], []
    if not isinstance(entries, list):
        return [], [f"{path.name}: expected a list of entries"]
    for n, e in enumerate(entries, 1):
        if not isinstance(e, dict) or any(not str(e.get(f) or "").strip() for f in FIELDS):
            problems.append(f"{path.name} entry {n}: needs {', '.join(FIELDS)}")
            continue
        try:
            expires = date.fromisoformat(str(e["expires"]))
        except ValueError:
            problems.append(f"{path.name} entry {n} ({e['id']}): expires must be YYYY-MM-DD")
            continue
        if expires < today:
            problems.append(f"{path.name} entry {n} ({e['id']}, {e['package']}): expired on {expires}; fix or renew it")
        elif expires > today + timedelta(days=MAX_DAYS):
            problems.append(f"{path.name} entry {n} ({e['id']}): expires more than {MAX_DAYS} days ahead")
        else:
            ids.append(str(e["id"]))
    return ids, problems


def run_with_retries(args: list[str], *, attempts: int = ATTEMPTS, waits=WAITS, runner=subprocess.run,
                     sleep=time.sleep) -> tuple[int, dict | None]:
    """Run pip-audit with a JSON report. Returns (exit code, report), or (code, None) after every try failed
    to produce a report. A report with findings, or a clean one, is final: it is not retried."""
    code = 1
    for attempt in range(1, attempts + 1):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.json"
            done = runner([sys.executable, "-m", "pip_audit", *args, "-f", "json", "-o", str(out)])
            code = done.returncode
            if out.exists() and out.stat().st_size:
                try:
                    report = json.loads(out.read_text())
                except json.JSONDecodeError:  # cut short (network failure mid-run): retried like no report
                    report = None
                # A failed run that lists no finding (a dependency skipped under --strict after a network failure) is
                # retried too; the last try's report is returned as it is.
                if report is not None and (code == 0 or findings(report) or attempt == attempts):
                    return code, report
        if attempt < attempts:
            wait = waits[min(attempt - 1, len(waits) - 1)]
            print(f"pip-audit gave no report (exit {code}); trying again in {wait}s", file=sys.stderr)
            sleep(wait)
    return code, None


def findings(report: dict) -> list[str]:
    out = []
    for dep in report.get("dependencies", []):
        for v in dep.get("vulns", []):
            fix = ", ".join(v.get("fix_versions") or []) or "no fixed version yet"
            out.append(f"{dep.get('name')} {dep.get('version')}: {v.get('id')} (fixed in: {fix})")
    return out


def main() -> int:
    ignores, problems = load_ignores()
    for p in problems:
        print(p, file=sys.stderr)
    if problems:
        return 1
    ignore_args = [a for i in ignores for a in ("--ignore-vuln", i)]
    with tempfile.TemporaryDirectory() as tmp:
        runtime = Path(tmp) / "python-runtime.txt"
        runtime.write_text(subprocess.run(
            [sys.executable, str(ROOT / "scripts/ci_checks/python_pins.py"), "--requirements"],
            check=True, capture_output=True, text=True).stdout)
        runs = {
            "app runtime": ["--strict", "-r", str(runtime), *ignore_args],
            "renderer lock": ["--strict", "--disable-pip", "--no-deps", "-r", str(ROOT / "renderer/requirements.txt"),
                              *ignore_args],
        }
        failed = False
        for name, args in runs.items():
            code, report = run_with_retries(args)
            if report is None:
                print(f"{name}: pip-audit never produced a report after {ATTEMPTS} tries (exit {code})", file=sys.stderr)
                failed = True
                continue
            found = findings(report)
            for f in found:
                print(f"{name}: {f}", file=sys.stderr)
            if found or code != 0:
                failed = True
                if not found:
                    print(f"{name}: pip-audit exited {code} without listing a finding", file=sys.stderr)
            else:
                skipped = len(ignores)
                print(f"{name}: no known vulnerabilities" + (f" ({skipped} ignored id(s) listed)" if skipped else ""))
    if failed:
        print(f"To skip an advisory with no fix, add it to {IGNORE_FILE.relative_to(ROOT)} with a reason and expiry.",
              file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
