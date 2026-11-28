"""Keep database values out of logs.

A database error carries the values it was given. SQLAlchemy prints the bound parameters
(the engine turns that off with `hide_parameters=True`, see db.py), but PostgreSQL's own
message does too: `DETAIL:  Key (gstin)=(19AAAAA0000A1Z5) already exists`, `Failing row
contains (...)`, `invalid input syntax for type uuid: "..."`. Any `log.exception(...)`
of such an error would copy a GSTIN, a name or an amount into CloudWatch.

`install()` wraps the log record factory, so it applies to every logger and every handler,
including the Lambda runtime's own. When a record's exception, or any exception in its
cause/context chain, is a database error, the record gets a stand-in exception instead:
the same traceback (code lines only), and a message naming each exception in the chain by
type, with SQLSTATE, schema, table, column and constraint names and the SQL text with
placeholders for database errors. The driver's message is never copied. A database error
passed as a %-argument is replaced the same way.
"""

import logging
from functools import cache

_installed = False
_SQL_LIMIT = 500


class DatabaseErrorWithheld(Exception):
    """Stands in for a database error in a log record. Its message holds no values."""


@cache
def _db_error_types() -> tuple[type, ...]:
    import sqlite3

    from sqlalchemy.exc import StatementError

    types: list[type] = [StatementError, sqlite3.Error]
    try:
        import psycopg

        types.append(psycopg.Error)
    except ImportError:  # pragma: no cover - psycopg is a dependency of the app
        pass
    return tuple(types)


def _is_db_error(exc: BaseException) -> bool:
    return isinstance(exc, _db_error_types())


def _chain(exc: BaseException) -> list[BaseException]:
    seen: list[BaseException] = []
    cur: BaseException | None = exc
    while cur is not None and cur not in seen and len(seen) < 10:
        seen.append(cur)
        cur = cur.__cause__ if cur.__cause__ is not None else (None if cur.__suppress_context__ else cur.__context__)
    return seen


def _describe_db(exc: BaseException) -> str:
    orig = getattr(exc, "orig", None) or exc
    parts = [type(orig).__name__ if orig is not exc else type(exc).__name__]
    if orig is not exc:
        parts[0] = f"{type(exc).__name__}({type(orig).__name__})"
    sqlstate = getattr(orig, "sqlstate", None)
    if sqlstate:
        parts.append(f"sqlstate={sqlstate}")
    diag = getattr(orig, "diag", None)
    if diag is not None:
        for name in ("schema_name", "table_name", "column_name", "constraint_name"):
            value = getattr(diag, name, None)
            if value:
                parts.append(f"{name.removesuffix('_name')}={value}")
    statement = getattr(exc, "statement", None)
    if isinstance(statement, str):
        parts.append(f"sql={statement[:_SQL_LIMIT]!r}")  # placeholders only: values are bound separately
    parts.append("(database message withheld from logs)")
    return " ".join(parts)


def _describe(exc: BaseException) -> str:
    if _is_db_error(exc):
        return _describe_db(exc)
    return f"{type(exc).__name__}: {exc}"


def safe_text(exc: BaseException) -> str:
    """One line for `exc` and its chain, with no database values."""
    return " <- ".join(_describe(e) for e in _chain(exc))


def needs_scrub(exc: BaseException) -> bool:
    return any(_is_db_error(e) for e in _chain(exc))


def scrub_record(record: logging.LogRecord) -> logging.LogRecord:
    exc_info = record.exc_info
    if exc_info and exc_info[1] is not None and needs_scrub(exc_info[1]):
        stand_in = DatabaseErrorWithheld(safe_text(exc_info[1]))
        stand_in.__suppress_context__ = True
        record.exc_info = (DatabaseErrorWithheld, stand_in, exc_info[2])
        record.exc_text = None
    if isinstance(record.args, tuple) and any(isinstance(a, BaseException) and needs_scrub(a) for a in record.args):
        record.args = tuple(safe_text(a) if isinstance(a, BaseException) and needs_scrub(a) else a for a in record.args)
    return record


def install() -> None:
    """Idempotent. Called when db.py is imported, so every process that can reach the database has it."""
    global _installed
    if _installed:
        return
    previous = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        return scrub_record(previous(*args, **kwargs))

    logging.setLogRecordFactory(factory)
    _installed = True
