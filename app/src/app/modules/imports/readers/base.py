"""What every platform reader shares (R1-M4): find the header row by name, read the seller's GSTIN
from its column, accept a zip entry by file name. A reader built on it is data (its profile) plus
its hold rule; it never touches the database or the object store, never logs a cell, and a file
whose headers it does not find is not its file."""

import dataclasses
import re

from app.modules.business.interface import gstin_state

from ..parsing import MappingProfile, SourceTable
from ..parsing.profiles import header_key

MIXED_GSTINS = "MIXED"  # never a valid GSTIN, so a file naming several sellers is refused as wrong_gstin
HEADER_ROWS = 10  # how far down a report's title lines the header row may sit


def known_state(n: dict, context: dict | None) -> bool:
    """Is the delivery state filled, and one Kartaa can read (when the state list was given)? An unread name holds its own
    row, where the seller picks the state, instead of stopping the whole file at confirm (#918)."""
    name = " ".join(str(n.get("ship_to_state") or "").split()).casefold()
    states = (context or {}).get("states")
    return bool(name) and (states is None or name in states)


def bill_ship_differ(n: dict, state_codes: dict[str, str] | None) -> bool:
    """A B2B row whose Bill To state (the first two characters of the Bill To GSTIN) is not the Ship To state, so the
    place of supply is Ship To's only if the goods went to the buyer itself and Bill To's if to a third party the buyer
    named (IGST Act s.10(1)(a), (b); CA expert v2, CA-4). The report does not say which, so the row is held. A Ship To
    state that is not in the state list counts as different. Not decided without a Bill To GSTIN with a state in the
    list (B2C files have none): the row is then read as before."""
    bill = gstin_state(str(n.get("buyer_gstin") or "").strip())
    if state_codes is None or bill not in state_codes.values():
        return False
    ship = state_codes.get(" ".join(str(n.get("ship_to_state") or "").split()).casefold())
    return ship != bill


class HeaderReader:
    id: str
    section: str
    report_type: str
    sheet: str | None = None

    def __init__(self, *, entry: str, markers: tuple[str, ...], excluded: tuple[str, ...] = (), gstin_header: str,
                 sheet: str | None = None):
        """`entry`: regex a zip entry's whole name must match. `markers`: headers that must all be
        present for a file to be this reader's. `excluded`: headers that, if present, make it another
        reader's (so two readers of one family never both claim a file)."""
        self._entry = re.compile(entry, re.IGNORECASE)
        self._markers = tuple(header_key(h) for h in markers)
        self._excluded = tuple(header_key(h) for h in excluded)
        self._gstin = header_key(gstin_header)
        self.sheet = sheet

    def profile(self) -> MappingProfile:  # pragma: no cover - the readers define it
        raise NotImplementedError

    def accepts(self, name: str) -> bool:
        return bool(self._entry.fullmatch(name))

    def _header(self, table: SourceTable) -> tuple[int, list[str]] | None:
        for i, row in enumerate(table.rows[:HEADER_ROWS]):
            keys = [header_key(c) for c in row]
            if all(m in keys for m in self._markers) and not any(x in keys for x in self._excluded):
                return i, keys
        return None

    def detect(self, table: SourceTable) -> bool:
        return self._header(table) is not None

    def has_rows(self, table: SourceTable) -> bool:
        """Is there any data below the header row? A month with no cash-back has a header and nothing else."""
        found = self._header(table)
        return found is not None and any(any(c.strip() for c in r) for r in table.rows[found[0] + 1 :])

    def gstin(self, table: SourceTable) -> str | None:
        found = self._header(table)
        if found is None or self._gstin not in found[1]:
            return None
        col = found[1].index(self._gstin)
        seen = []
        for row in table.rows[found[0] + 1 :]:
            value = row[col].strip().upper() if len(row) > col else ""
            if value and value not in seen:
                seen.append(value)
        if len(seen) > 1:
            return MIXED_GSTINS  # one file, several GSTINs: the caller keeps one business's rows or refuses it whole
        return seen[0] if seen else None

    def keep_gstin(self, table: SourceTable, keep: str) -> tuple[SourceTable, dict[str, int]]:
        """#875: the table with every data row of another GSTIN blanked, and how many rows each other GSTIN had. Rows are
        blanked, not removed, so every kept row keeps its source row number (the file and row it came from)."""
        found = self._header(table)
        if found is None or self._gstin not in found[1]:
            return table, {}
        col, start = found[1].index(self._gstin), found[0] + 1
        others: dict[str, int] = {}
        rows = list(table.rows[:start])
        for row in table.rows[start:]:
            value = row[col].strip().upper() if len(row) > col else ""
            if value and value != keep:
                others[value] = others.get(value, 0) + 1
                rows.append([""] * len(row))
            else:
                rows.append(row)
        return dataclasses.replace(table, rows=rows), others
