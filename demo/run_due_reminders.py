"""Local demo only: run the daily due-date reminder task now (#616, D-143), as if today were the date given.

    ./demo.sh reminders [YYYY-MM-DD]      (demo/enable-due-reminders.sql turns the switch on first)

The emails go where every demo email goes (build/mail/outbox.jsonl); `./demo.sh codes` prints them in full.
"""

import json
import sys
import uuid
from datetime import date

import app.api  # noqa: F401 (registers modules and the database session, as the worker does)
from app.modules.filing import interface as filing
from app.modules.identity.providers import mailer
from platform_common.auth import debug_env
from platform_common.clock import get_clock

if not debug_env():
    sys.exit("This is for the local demo only.")
on = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else get_clock().today()
print(json.dumps(filing.run_due_reminders(mailer(), on, "http://localhost:5173", f"demo-due-{uuid.uuid4()}")))
