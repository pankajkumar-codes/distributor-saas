"""What each file in a marketplace's zip is for (#936).

A seller zips what a marketplace gave them for the month: sales reports, its own GSTR-1 workbook, Meesho's invoice list, fee
invoices. The card uses every file it knows and names the rest, instead of refusing the zip for one of them. Sorted by what
a file holds, never by its name, with the safety limits of "A zip of your reports" (bundle.py); a zip that breaks one is
refused whole, as before.

Pure: `sort` reads the bytes and stages nothing. `notes` turns the stored list into the sentences the card shows.
"""

import zipfile
from dataclasses import dataclass, field

from . import doc_numbers, summaries
from .bundle import JUNK_NAMES, BundleFile, BundleRefused, Limits, open_bundle
from .parsing import FileRejected
from .reading import Refused, file_tables, reader_matches
from .side_files import recognise

SALES, COMPARED, NUMBERS, NOT_NEEDED = "sales", "compared", "numbers", "not_needed"
USES = {SALES: "sales", COMPARED: "compared with your sales", NUMBERS: "invoice numbers"}
# Every other code is a file the seller has to look at: nothing in it reached a return.
WARNINGS = {
    "unknown": "Kartaa couldn't tell what {name} is, so nothing in it is counted. If it is a sales report, upload it on its own.",
    "too_large": "{name} is too large to read inside a zip, so nothing in it is counted. Upload it on its own.",
    "stock_transfer_report": "{name} is a stock transfer report, which Kartaa can't read yet. Add each transfer invoice under"
                             " Your own sales invoices before you file.",
    "gstr1_summary": "{name} is another marketplace's GSTR-1 summary. Upload it under that marketplace.",
    "other_gstin": "{name} is for a different GSTIN than your business, so it isn't used.",
    "one_at_a_time": "{name} isn't used: a zip can hold one file of its kind. Upload it on its own.",
}
_SIDE = {"fee_report", "order_invoices_list", "invoice_pdfs_zip"}


@dataclass
class Sorted:
    sales: list[BundleFile] = field(default_factory=list)
    summary: tuple[BundleFile, summaries.Found] | None = None
    numbers: BundleFile | None = None
    pdfs: list[BundleFile] = field(default_factory=list)
    uses: dict[int, str] = field(default_factory=dict)  # each file's number in the zip: what it is for
    names: dict[int, str] = field(default_factory=dict)

    @property
    def usable(self) -> bool:
        """The zip holds something this card uses. Meesho's own TAX_INVOICE zip (its list and the invoices listed) is read
        as it always was, and so is a zip with nothing usable in it, which says what it is."""
        kinds = set(self.uses.values())
        return bool(kinds & {SALES, COMPARED}) or (NUMBERS in kinds and not kinds <= {NUMBERS, NOT_NEEDED})

    def listed(self) -> list[dict] | None:
        """Each file's name and what it was for; None when every file is a sales report, which needs no list."""
        if len(self.uses) in (0, 1) or set(self.uses.values()) == {SALES}:
            return None
        return [{"name": self.names[n], "use": use} for n, use in sorted(self.uses.items())]


def sort(section: str, file_name: str, content: bytes, readers: list, limits: Limits) -> Sorted | None:
    """The zip's files by what they are for, or None when it breaks a limit or isn't a zip."""
    try:
        files = open_bundle(content, limits)
    except (BundleRefused, zipfile.BadZipFile):
        return None
    out = Sorted()
    for f in files:
        if f.size == 0 or f.name.casefold() in JUNK_NAMES or f.name.startswith(("._", "~$")):
            continue
        out.names[f.n] = f.name
        out.uses[f.n] = _use(out, section, file_name, f, readers)
    return out


def _use(out: Sorted, section: str, zip_name: str, f: BundleFile, readers: list) -> str:
    if not f.data:
        return "too_large"
    if f.name.lower().endswith(".pdf"):
        out.pdfs.append(f)
        return NOT_NEEDED
    if section == "meesho" and doc_numbers.find(f.name, f.data) is not None:
        if out.numbers is not None:
            return "one_at_a_time"
        out.numbers = f
        return NUMBERS
    if (market := summaries.marketplace_of(f.data)) is not None:
        if market != section:
            return "gstr1_summary"
        if out.summary is not None:
            return "one_at_a_time"
        out.summary = (f, summaries.Found(market, f.data, (f.name, zip_name)))
        return COMPARED
    try:
        if f.name.lower().endswith((".csv", ".xlsx")) and all(
                reader_matches(readers, t) for t in file_tables(f.name, f.data, readers)):
            out.sales.append(f)
            return SALES
    except (Refused, FileRejected):
        pass
    code = recognise(f.name, f.data)
    return NOT_NEEDED if code in _SIDE else code or "unknown"


def notes(contents: list[dict] | None) -> tuple[str | None, list[str]]:
    """(what the zip's files were used for, what the seller has to look at), or (None, []) for a file that wasn't sorted."""
    if not contents:
        return None, []
    used = [f"{c['name']} ({USES[c['use']]})" for c in contents if c["use"] in USES]
    spare = [c["name"] for c in contents if c["use"] == NOT_NEEDED]
    pdfs = [n for n in spare if n.lower().endswith(".pdf")]
    left = [n for n in spare if n not in pdfs]
    if pdfs:
        left.append(f"{len(pdfs)} PDF{'' if len(pdfs) == 1 else 's'}")
    note = f"Used from this zip: {', '.join(used)}." if used else ""
    if left:
        note += f" Not needed for your sales: {', '.join(left)}."
    if pdfs:
        note += " If a PDF is a bill to you, such as a fee invoice, add it under Purchases to claim its GST."
    return note.strip() or None, [WARNINGS.get(c["use"], WARNINGS["unknown"]).format(name=c["name"]) for c in contents
                                  if c["use"] not in USES and c["use"] != NOT_NEEDED]
