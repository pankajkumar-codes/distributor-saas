"""Local demo only: run the daily closed-business task now (issue #699 part 3, D-160): the 7-day reminder and the
day-30 erase. `./demo.sh closures remind|erase` first moves every closing business's erase date (demo SQL).

The emails go where every demo email goes (build/mail/outbox.jsonl); `./demo.sh codes` prints them in full.
"""

import json
import sys
import uuid

import app.api  # noqa: F401 (registers modules, the database session and the file store, as the worker does)
from app.account import closure
from app.modules.identity.providers import mailer
from platform_common.auth import debug_env
from platform_common.clock import get_clock

if not debug_env():
    sys.exit("This is for the local demo only.")
clock = get_clock()
print(json.dumps(closure.run_daily(mailer(), clock.now(), clock.today(), f"demo-closures-{uuid.uuid4()}")))
