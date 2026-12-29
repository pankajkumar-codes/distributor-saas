"""Reads refdata rows by key and date (LLD-0 §6.4).

The whole of refdata.values, refdata.state_codes and refdata.uqc_codes is a few hundred rows, so each
container keeps one snapshot in memory, keyed by the latest refdata.loads id. Every
call asks the database for that id (one indexed row) and reloads the snapshot when
it has changed, so a migrator load is picked up by the next request.

`tx` is the unit of work's session (uow.tx). refdata is global, so any unit of work
reads it, as app_rw or app_ro.
"""

import datetime as dt
import hashlib
import re
import threading
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

CONFIRMED = {"product": ("po_confirmed",), "tax": ("expert_confirmed", "ca_confirmed")}


class RefdataMissing(LookupError):
    """No row, or more than one, covers `key` on `on`."""

    def __init__(self, key: str, on: dt.date, found: int = 0):
        super().__init__(f"refdata {key!r} on {on.isoformat()}: {found} rows cover the date, need exactly 1")
        self.key, self.on, self.found = key, on, found


class RefdataUnconfirmed(Exception):
    """The row in force is still provisional (or confirmed by the wrong party for its kind)."""

    def __init__(self, key: str, on: dt.date, status: str, kind: str):
        super().__init__(f"refdata {key!r} on {on.isoformat()} is {status} ({kind} rows need {CONFIRMED[kind]})")
        self.key, self.on, self.status, self.kind = key, on, status, kind


@dataclass(frozen=True)
class _Row:
    value: str
    type: str
    kind: str
    status: str
    valid_from: dt.date
    valid_to: dt.date | None
    source_url: str = ""

    def covers(self, on: dt.date) -> bool:
        return self.valid_from <= on and (self.valid_to is None or on < self.valid_to)


@dataclass(frozen=True)
class _Snapshot:
    load_id: object
    values: dict[str, tuple[_Row, ...]]
    states: dict[str, tuple[tuple[str, dt.date, dt.date | None], ...]]
    units: dict[str, tuple[tuple[str, dt.date, dt.date | None], ...]]


_lock = threading.Lock()
_snapshot: _Snapshot | None = None


def _load_id(tx: Session):
    """The latest refdata.loads id, asked once per transaction (#492). A request reads many values (an invoice of one
    line read about 26), and each used to ask again: a third of the statements an invoice save sent. Within one
    transaction the answer is the transaction's own view, so the first answer stands until it ends; the next
    transaction asks again and so still sees a migrator load at once."""
    current = tx.get_transaction()
    cached = tx.info.get("refdata_load")
    if current is not None and cached is not None and cached[0] is current:
        return cached[1]
    load_id = tx.execute(text("select id from refdata.loads order by at desc, id limit 1")).scalar()
    tx.info["refdata_load"] = (tx.get_transaction(), load_id)
    return load_id


def _current(tx: Session) -> _Snapshot:
    global _snapshot
    # Races, all benign: two requests that miss together both rebuild and the last
    # writer wins (both built a snapshot of the same rows or of a later load). A load
    # that commits between the id read below and the row reads gives a snapshot tagged
    # with the older id but holding newer rows; the next call sees the newer id and
    # rebuilds. Each table is read by one statement, so each is consistent in itself, and
    # values and state codes don't depend on each other.
    load_id = _load_id(tx)
    snap = _snapshot
    if snap is not None and snap.load_id == load_id:
        return snap
    values: dict[str, list[_Row]] = {}
    for key, value, type_, kind, status, valid_from, valid_to, source_url in tx.execute(
        text("select key, value, type, kind, status, valid_from, valid_to, source_url from refdata.values")
    ):
        values.setdefault(key, []).append(_Row(value, type_, kind, status, valid_from, valid_to, source_url))
    states: dict[str, list] = {}
    for code, name, valid_from, valid_to in tx.execute(
        text("select code, name, valid_from, valid_to from refdata.state_codes")
    ):
        states.setdefault(code, []).append((name, valid_from, valid_to))
    units: dict[str, list] = {}
    for code, name, valid_from, valid_to in tx.execute(
        text("select code, display_name, valid_from, valid_to from refdata.uqc_codes")
    ):
        units.setdefault(code, []).append((name, valid_from, valid_to))
    snap = _Snapshot(
        load_id,
        {k: tuple(v) for k, v in values.items()},
        {k: tuple(v) for k, v in states.items()},
        {k: tuple(v) for k, v in units.items()},
    )
    with _lock:
        _snapshot = snap
    return snap


def _row(tx: Session, key: str, on: dt.date) -> _Row:
    if isinstance(on, dt.datetime) or not isinstance(on, dt.date):
        raise TypeError("`on` is a business date (Clock.today()), not a datetime")
    rows = [r for r in _current(tx).values.get(key, ()) if r.covers(on)]
    if len(rows) != 1:
        raise RefdataMissing(key, on, len(rows))
    return rows[0]


def _typed(row: _Row):
    if row.type == "integer":
        return int(row.value)
    if row.type == "decimal":
        return Decimal(row.value)
    if row.type == "boolean":
        return row.value == "true"
    if row.type == "pattern":
        return re.compile(row.value)
    return row.value  # text, enum


def value_on(tx: Session, key: str, on: dt.date) -> Decimal | int | str | bool | re.Pattern:
    """The value of `key` in force on `on`, read as its type. Raises RefdataMissing."""
    return _typed(_row(tx, key, on))


def digest_on(tx: Session, prefix: str, on: dt.date) -> str:
    """A digest of every value whose key starts with `prefix` on that date: it changes when any of them does."""
    held = sorted(f"{key}={r.value}" for key, rows in _current(tx).values.items() if key.startswith(prefix)
                  for r in rows if r.covers(on))
    return hashlib.sha256("\n".join(held).encode()).hexdigest()


def first_valid_from(tx: Session, key: str) -> dt.date | None:
    """The earliest date `key` has a row for, or None for a key with no rows. Lets a caller
    tell "this date is before the rule's history" (a date the app doesn't support) from a
    gap, an overlap or a missing key (a refdata defect: 500)."""
    rows = _current(tx).values.get(key, ())
    return min((r.valid_from for r in rows), default=None)


def provenance_on(tx: Session, key: str, on: dt.date) -> tuple[bool, str]:
    """(confirmed, source_url) of the row in force: confirmed as `require_confirmed` means
    it, without raising. For showing a "not confirmed" marker beside a value."""
    row = _row(tx, key, on)
    return row.status in CONFIRMED[row.kind], row.source_url


def require_confirmed(tx: Session, key: str, on: dt.date) -> None:
    """For go-live checks: raises unless the row in force is confirmed by the right party
    (po_confirmed for product rows; expert_ or ca_confirmed for tax rows) [RM4-9]."""
    row = _row(tx, key, on)
    if row.status not in CONFIRMED[row.kind]:
        raise RefdataUnconfirmed(key, on, row.status, row.kind)


def _name_on(table: dict, code: str, on: dt.date) -> str | None:
    if isinstance(on, dt.datetime) or not isinstance(on, dt.date):
        raise TypeError("`on` is a business date (Clock.today()), not a datetime")
    names = [
        name
        for name, valid_from, valid_to in table.get(code, ())
        if valid_from <= on and (valid_to is None or on < valid_to)
    ]
    return names[0] if len(names) == 1 else None


def state_name(tx: Session, code: str, on: dt.date) -> str | None:
    """The state or UT name for a two-digit GST code on `on`, or None if the code isn't
    valid on that date. Asking is not an error: an unknown code is user input."""
    return _name_on(_current(tx).states, code, on)


def uqc_name(tx: Session, code: str, on: dt.date) -> str | None:
    """The display name of a unit (UQC) on `on`, or None if the code isn't on the list
    then. Like state_name, an unknown code is user input, not an error."""
    return _name_on(_current(tx).units, code, on)


def uqc_codes(tx: Session, on: dt.date) -> dict[str, str]:
    """Every unit valid on `on`, code -> display name, for the product screen's picker."""
    snap = _current(tx)
    return {code: name for code in sorted(snap.units) if (name := _name_on(snap.units, code, on)) is not None}


def _reset_cache() -> None:
    """Tests only: forget the snapshot."""
    global _snapshot
    with _lock:
        _snapshot = None


def state_codes(tx: Session, on: dt.date) -> list[tuple[str, str]]:
    """Every (code, name) loaded and valid on `on`, by code. Only what refdata holds:
    a code missing from the load is missing here."""
    if isinstance(on, dt.datetime) or not isinstance(on, dt.date):
        raise TypeError("`on` is a business date (Clock.today()), not a datetime")
    out = []
    for code, rows in _current(tx).states.items():
        names = [name for name, valid_from, valid_to in rows if valid_from <= on and (valid_to is None or on < valid_to)]
        if len(names) == 1:
            out.append((code, names[0]))
    return sorted(out)


def gst_rates(tx: Session, on: dt.date) -> list[Decimal]:
    """The GST rates on refdata gst.allowed_rates on `on`, ascending (LLD-3 L3-4; #727 replaced the unread
    gst.rate_values, whose loaded rows could not take 12 back). Empty
    before the first row (before GST began); a gap after it raises RefdataMissing, as
    value_on does. The list only catches typos: it never says which rate fits a product
    (GC-P3)."""
    rows = _current(tx).values.get("gst.allowed_rates", ())
    if rows and all(on < r.valid_from for r in rows):
        return []
    return sorted(Decimal(v.strip()) for v in str(value_on(tx, "gst.allowed_rates", on)).split(","))
