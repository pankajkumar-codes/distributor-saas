# The identity suite's PostgreSQL client: the real migrations, as app_rw.
from app.modules.identity.tests.conftest import pg_client  # noqa: F401
# The filing suite's per-test database copy (`pg`), for the client view tests (D-135).
from app.modules.filing.tests.conftest import pg, template_db  # noqa: E402, F401
