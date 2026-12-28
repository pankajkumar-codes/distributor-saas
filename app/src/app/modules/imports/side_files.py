"""Files a marketplace gives a seller beside the sales report, said for what they are (#853). Pure: file, sheet and
column names only, never a value under them.

Asked only after a card could not read a file (`unknown_layout`, `unreadable_file`, `bad_zip`), so a real sales report is
never affected. Each answer is an upload reject code with its own plain message (`uploads.REJECT_MESSAGES`):

- `gstr1_summary`: Amazon's "GST Ready-to-File GSTR-1" workbook (sheets B2C Small and HSN Summary), or Flipkart's
  GSTR Return Report (sheets named "... in GSTR-1"), on a card or in a zip where summaries.py doesn't read it (#910).
- `stock_transfer_report` (#911): goods moved between the seller's own GSTINs (Amazon's Stock Transfer Report). Told by a
  header that names both a supplier's (or sender's) and a receiver's GSTIN. No real file has been seen, so none is read.
- `fee_report`: Flipkart's Commission Invoice Transaction Details, or Meesho's commission invoice backup.
- `order_invoices_list`: Meesho's Tax_invoice_details workbook (sheet Invoice_Info), the list of its per-order invoices.
- `invoice_pdfs_zip`: a zip of invoice PDFs (Meesho's per-order invoices, or a monthly fee invoice).
"""

import io
import re
import zipfile

from .parsing import FileRejected, sheet_names
from .parsing.files import MAX_FILE_BYTES, read_head

GSTR1_NAME = re.compile(r"(^|/)GSTR-?1[^/]*\.xlsx$", re.I)


HEAD_ROWS = 1
SENDER, RECEIVER = ("supplier", "sender", "consignor", "ship from"), ("receiver", "recipient", "consignee", "ship to")


def _stock_transfer(name: str, data: bytes) -> str | None:
    """A header with one GSTIN column for who sends the goods and one for who receives them."""
    try:
        rows = read_head(data, name, rows=HEAD_ROWS).rows
    except (FileRejected, Exception):  # noqa: BLE001 - anything unreadable is just not recognised
        return None
    gstins = [c.casefold().replace("_", " ") for c in (rows[0] if rows else []) if "gstin" in c.casefold()]
    sends = any(w in c for c in gstins for w in SENDER)
    return "stock_transfer_report" if sends and any(w in c for c in gstins for w in RECEIVER) else None


def _xlsx(data: bytes) -> str | None:
    try:
        sheets = {s.strip().casefold() for s in sheet_names(data)}
    except (FileRejected, Exception):  # noqa: BLE001 - anything unreadable is just not recognised
        return None
    if {"b2c small", "hsn summary"} <= sheets or any("in gstr-1" in s for s in sheets):
        return "gstr1_summary"
    if "commission invoice transactions" in sheets:
        return "fee_report"
    if "invoice_info" in sheets:
        return "order_invoices_list"
    return _stock_transfer("content.xlsx", data)


def _zip(name: str, data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if not n.endswith("/")]
            only = z.read(names[0]) if len(names) == 1 and z.getinfo(names[0]).file_size <= MAX_FILE_BYTES else None
    except (zipfile.BadZipFile, ValueError, OSError, RuntimeError):
        return None
    if not names:
        return None
    if any(GSTR1_NAME.search(n) for n in names):
        return "gstr1_summary"
    if "commission" in name.casefold():
        return "fee_report"
    pdfs = [n for n in names if n.lower().endswith(".pdf")]
    if pdfs and all(n.lower().endswith(".pdf") or n.lower().endswith("tax_invoice_details.xlsx") for n in names):
        return "invoice_pdfs_zip"
    return _stock_transfer(names[0], only) if only else None


def recognise(file_name: str, data: bytes) -> str | None:
    """The reject code for a known side file, or None."""
    low = file_name.lower()
    if low.endswith(".zip"):
        return _zip(file_name, data)
    if low.endswith(".xlsx"):
        return _xlsx(data)
    return _stock_transfer(file_name, data) if low.endswith((".csv", ".txt")) else None
