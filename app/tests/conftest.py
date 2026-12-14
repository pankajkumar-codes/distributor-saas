# The identity suite's PostgreSQL client: the real migrations, as app_rw.
from app.modules.identity.tests.conftest import pg_client  # noqa: F401
# The filing suite's per-test database copy (`pg`), for the client view tests (D-135).
from app.modules.filing.tests.conftest import pg, template_db  # noqa: E402, F401
# The sales suite's shop and closing business, for erasing a closed business (issue #699 part 3).
from app.modules.sales.tests.test_closure_postgres import closing  # noqa: E402, F401
from app.modules.sales.tests.test_data_export_postgres import shop  # noqa: E402, F401
