"""The number and date printed on a marketplace's credit-note PDF (#907). Runs only in the sandbox's child.

Meesho's reports don't give a price-cut note's date; its PDF prints "Credit Note No:" and "Credit Note Date:". Nothing else
of the page is kept. A PDF that can't be read, or doesn't print both once, gives nothing: the date is then the month's end.
"""

import re

from .extract import parse_date, text_of
from .interface import Limits, PdfRefused
from .layout import read_rows

NUMBER = re.compile(r"Credit Note No\s*:\s*([A-Za-z0-9/-]+)", re.I)
DATE = re.compile(r"Credit Note Date\s*:\s*([0-9]{2}[-/.][0-9]{2}[-/.][0-9]{4})", re.I)


def printed(pdf: bytes, limits: Limits) -> tuple[str, str] | None:
    """(number, DD-MM-YYYY date) of the one note a PDF prints, or None."""
    try:
        text = "\n".join(text_of(row) for rows in read_rows(pdf, limits) for row in rows or [])
    except PdfRefused:
        return None
    numbers, dates = set(NUMBER.findall(text)), set(DATE.findall(text))
    if len(numbers) != 1 or len(dates) != 1:
        return None
    day = parse_date(dates.pop())
    return (numbers.pop(), day) if day else None
