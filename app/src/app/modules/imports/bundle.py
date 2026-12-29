"""A bundle: one ZIP of mixed report files, opened safely and sorted by what each file holds (bundle plan, PR 1).

Two steps, both pure (no database, no object store, nothing logged from a cell):

1. `open_bundle` applies the guards. A failed guard is a safety matter, so it refuses the whole zip with one
   plain reason (`BundleRefused`). Folders are allowed; only each file's base name is used, and the path inside the
   zip is never kept. A zip inside the zip is opened once (`max_depth` 1); deeper is refused.
2. `classify` says what each file is, from its content, never from its name. A PDF by its first bytes and, when the
   caller can look inside it (`pdf_kind`, #946), by whether it is a bill to the business or a marketplace's own invoice
   for an order, which are not sales. A workbook or
   CSV by its header row, asked of every registered reader (the same `detect` the single-file upload uses). Exactly
   one report matches, or the file is "not used" with a plain reason: nothing is guessed. A file whose report the
   business did not choose at setup is `not_selected`, listed and never read further.

It creates no rows, no tables and no uploads. Staging a classified bundle (one ordinary upload per used file) is a
later step that reuses the upload pipeline unchanged, so dedup, holds, review and confirm are not reimplemented here.
"""

import io
import re
import stat
import unicodedata
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from app.modules.refdata import value_on

from .parsing import FileRejected, sheet_names
from .parsing.files import read_head
from .readers import SECTIONS, readers_for
from .readers.base import HEADER_ROWS
from .side_files import recognise
from .summaries import marketplace_of

PDF_MAGIC = b"%PDF-"
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # an old .xls (or .doc): not read here
UTF32_LE_BOM = b"\xff\xfe\x00\x00"  # starts like a UTF-16 one; it is UTF-32, which we do not read
ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")
PHOTO_MAGICS = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")
HEIC_AT = len(b"\x00\x00\x00\x00")  # a HEIC photo names its brand right after the box size
HEIC_BRANDS = (b"ftyphei", b"ftypmif1", b"ftyphev")
SIDE_FILES = ("fee_report", "stock_transfer_report")  # files a marketplace gives beside its sales report (#853, #911)
PdfKind = Callable[[bytes], str | None]  # why a PDF is not a sale (`reading.not_a_sale`), or None
ENTRY_FACTOR = 4  # entries (folders included) allowed per file the bundle may hold
JUNK_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}

# What a person reads for each outcome. The code is stable; the words are product copy.
REASONS = {
    "empty": "This file is empty.",
    "too_large": "This file is too large.",
    "system_file": "Your computer added this file; it is not a report.",
    "old_excel": "This is an old Excel file (.xls). Save it as .xlsx and add it again.",
    "not_a_report": "This file type is not used.",
    "unreadable": "We could not read this file.",
    # #946: files of a month's folder that are not sales, said before anything is read
    "bill_marketplace_fee": "This is a marketplace's bill (or credit note) for its own fees, not one of your sales. Kartaa"
                            " keeps it so you can add it to Purchases.",
    "bill_to_you": "This is a bill made out to your business, not one of your sales. Kartaa keeps it so you can add it to"
                   " Purchases.",
    "marketplace_order_invoice": "This is a marketplace's own invoice for an order. Your sale is already in its sales report,"
                                 " so adding this would count it twice. If you bought this, add it under Purchases.",
    "photo": "This is a photo. If it is a bill you received, add it under Purchases. If it is an invoice you issued, AI can read it"
             " once you continue, and nothing counts until you check it.",
    "fee_report": "This lists the marketplace's fees. They are not your sales, so this file isn't needed. Their GST shows in"
                  " your GSTR-2B.",
    "stock_transfer_report": "This is a stock transfer report: goods moved between your own GSTINs. Kartaa can't read it yet."
                             " Before you file, add each transfer invoice under Your own sales invoices, with your other"
                             " GSTIN as the buyer.",
    "utf16": "This text file is saved as UTF-16. Save it as CSV UTF-8 and add it again.",
    "no_match": "We could not tell which report this is.",
    "ambiguous": "This matches more than one report, so we did not guess.",
    "not_selected": "This report is not selected for your business.",
}
# Why the whole zip is refused (safety, not classification).
REFUSALS = {
    "not_a_zip": "This is not a readable zip file.",
    "empty_zip": "The zip has no files in it.",
    "too_many_files": "The zip holds too many files.",
    "too_big": "The zip expands to more than we can read.",
    "too_deep": "The zip has zips inside zips, nested too deep.",
    "unsafe_name": "The zip has a file with a path or name we do not accept.",
    "symlink": "The zip has a link in it, which we do not accept.",
    "encrypted": "The zip is password protected.",
    "duplicate_name": "The zip has two files with the same name. Rename one and zip again.",
    "damaged": "The zip has a damaged or unsupported file in it.",
}


class BundleRefused(ValueError):
    """The whole zip is refused. `code` is stable; `str()` is the plain reason."""

    def __init__(self, code: str):
        super().__init__(REFUSALS[code])
        self.code = code


@dataclass(frozen=True)
class Limits:
    max_files: int
    max_total_bytes: int  # everything inflated, all levels together
    max_file_bytes: int  # one file; a bigger one is listed as too large, not read
    max_depth: int  # 1: a zip inside the zip is opened; a zip inside that is refused


def limits_on(tx: Session, today: date) -> Limits:
    """The caps from refdata (`imports.bundle.*`, provisional product rows)."""
    return Limits(
        max_files=int(value_on(tx, "imports.bundle.max_files", today)),
        max_total_bytes=int(value_on(tx, "imports.bundle.max_total_bytes", today)),
        max_file_bytes=int(value_on(tx, "imports.bundle.max_file_bytes", today)),
        max_depth=int(value_on(tx, "imports.bundle.max_depth", today)),
    )


@dataclass(frozen=True)
class BundleFile:
    n: int  # position in the bundle, from 1, in archive order (a nested zip's files follow it in place)
    name: str  # the base name only
    data: bytes  # empty for a file over the per-file cap (not inflated)
    size: int  # its real size in bytes
    folder: str = ""  # every folder it was in, zips inside the zip included; only `place_of` and `says_non_gst` read it


@dataclass(frozen=True)
class Outcome:
    n: int
    name: str
    size: int
    section: str | None  # a section from `readers.SECTIONS`, or None
    state: str  # "used" | "not_used" | "not_selected"
    reason_code: str | None
    reason: str | None


Entry = tuple[str, str, bytes, int, str]  # (nearest folder, base name, data, size, every folder)


def open_bundle(content: bytes, limits: Limits) -> list[BundleFile]:
    """The files of the zip, flat, in archive order. Raises BundleRefused when a guard fails.

    Two files with one base name in different folders (`Jan/report.xlsx`, `Feb/report.xlsx`) are a normal way to zip a
    month of reports, not a safety matter: each gets its folder's name in front (`Jan - report.xlsx`). The same
    name in the same place twice, or a clash that remains after that, still refuses the zip."""
    entries: list[Entry] = []
    budget = [limits.max_total_bytes]  # shared by every level, so a zip of zips cannot get round the cap
    _open(content, limits, 0, "", entries, budget)
    if not entries:
        raise BundleRefused("empty_zip")
    names = _unique_names(entries)
    return [BundleFile(n=i, name=name, data=data, size=size, folder=path)
            for i, (name, (_, _, data, size, path)) in enumerate(zip(names, entries, strict=True), 1)]


def _key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _unique_names(entries: list[Entry]) -> list[str]:
    counts: dict[str, int] = {}
    for _, base, *_ in entries:
        counts[_key(base)] = counts.get(_key(base), 0) + 1
    names = [f"{folder} - {base}" if folder and counts[_key(base)] > 1 else base for folder, base, *_ in entries]
    if len({_key(n) for n in names}) != len(names):
        raise BundleRefused("duplicate_name")
    return names


def _open(content: bytes, limits: Limits, depth: int, label: str, entries: list[Entry],
          budget: list[int], above: str = "") -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise BundleRefused("not_a_zip") from exc
    infos = archive.infolist()
    if len(infos) > limits.max_files * ENTRY_FACTOR:  # folders are free in `max_files`; the directory itself is bounded
        raise BundleRefused("too_many_files")
    for info in infos:
        if info.is_dir():
            continue
        if info.flag_bits & 0x1:
            raise BundleRefused("encrypted")
        if stat.S_ISLNK(info.external_attr >> 16):
            raise BundleRefused("symlink")
        folder, base = _folder_and_base(info.filename)
        path = "/".join(p for p in (above, info.filename.replace("\\", "/").rpartition("/")[0]) if p)
        folder = folder or label  # a file at the top of an inner zip is told apart by that zip's name
        if len(entries) + 1 > limits.max_files:
            raise BundleRefused("too_many_files")
        if info.file_size > limits.max_file_bytes:
            # Listed as too large and never inflated. The declared size is only trusted to say "too big": a file that
            # claims to be small and inflates past the cap is stopped by `_inflate`.
            entries.append((folder, base, b"", info.file_size, path))
            continue
        data = _inflate(archive, info, min(limits.max_file_bytes, budget[0]))
        budget[0] -= len(data)
        if _is_nested_zip(data):
            if depth + 1 > limits.max_depth:
                raise BundleRefused("too_deep")
            _open(data, limits, depth + 1, _stem(base), entries, budget, f"{path}/{base}".lstrip("/"))
            continue
        entries.append((folder, base, data, len(data), path))


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0] if "." in name else name


def _folder_and_base(raw: str) -> tuple[str, str]:
    """The immediate folder (its name only, used to tell two clashing names apart) and the base name of an entry. A path
    that climbs out (`..`), starts at a root or a drive, or holds a control character is refused; the rest of the folders
    a person zipped are dropped."""
    path = raw.replace("\\", "/")
    parts = path.split("/")
    if path.startswith("/") or (len(path) > 1 and path[1] == ":") or ".." in parts or any(map(_unsafe_char, path)):
        raise BundleRefused("unsafe_name")
    base = parts[-1].strip()
    if not base:
        raise BundleRefused("unsafe_name")
    folders = parts[:-1]
    return (folders[-1].strip() if folders else ""), base


BIDI_CONTROLS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")  # can make a name read backwards


def _unsafe_char(c: str) -> bool:
    """A control character or a bidi override. Other characters pass: a non-breaking space or a zero-width mark is what
    Windows and Excel exports really produce, and refusing the whole zip for one would be wrong."""
    return unicodedata.category(c) == "Cc" or c in BIDI_CONTROLS


def _inflate(archive: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes:
    """The entry's bytes, read with a hard cap that counts what actually comes out, so a small archive that
    expands enormously is stopped part-way."""
    if cap < 0:
        raise BundleRefused("too_big")
    try:
        with archive.open(info) as handle:
            data = handle.read(cap + 1)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as exc:
        raise BundleRefused("damaged") from exc
    if len(data) > cap:
        # Past the cap or the remaining total: too big. (An entry that lies about its size normally ends as `damaged`:
        # `zipfile` stops at the declared size and fails its CRC.)
        raise BundleRefused("too_big")
    return data


def _is_nested_zip(data: bytes) -> bool:
    """A zip that is not an Office file. An .xlsx (or .docx) is a zip too; it carries `[Content_Types].xml`."""
    if not data.startswith(ZIP_MAGICS):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as inner:
            return "[Content_Types].xml" not in inner.namelist()
    except zipfile.BadZipFile:
        return False


def _is_xlsx(data: bytes) -> bool:
    if not data.startswith(ZIP_MAGICS):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as inner:
            return "xl/workbook.xml" in inner.namelist()
    except zipfile.BadZipFile:
        return False


def classify(files: list[BundleFile], *, selected: frozenset[str] | None = None,
             pdf_kind: PdfKind | None = None) -> list[Outcome]:
    """What each file is. `selected` is the sections the business chose (None: every section is selected);
    `pdf_kind` looks inside a PDF (None: every PDF is taken for an own invoice).
    Never raises for a bad file: a file that cannot be used is listed with its reason."""
    return [_classify_one(f, selected, pdf_kind) for f in files]


def _out(f: BundleFile, section: str | None, state: str, code: str | None) -> Outcome:
    return Outcome(f.n, f.name, f.size, section, state, code, REASONS[code] if code else None)


def _classify_one(f: BundleFile, selected: frozenset[str] | None, pdf_kind: PdfKind | None) -> Outcome:
    if f.size == 0:
        return _out(f, None, "not_used", "empty")
    if not f.data:  # over the per-file cap: never inflated
        return _out(f, None, "not_used", "too_large")
    if f.name.casefold() in JUNK_NAMES or f.name.startswith("._") or f.name.startswith("~$"):
        return _out(f, None, "not_used", "system_file")
    section, code = _section_of(f.data, pdf_kind)
    if section is None:
        return _out(f, None, "not_used", code)
    if selected is not None and section not in selected:
        return _out(f, section, "not_selected", "not_selected")
    return _out(f, section, "used", None)


MARKETPLACES = ("amazon", "flipkart", "meesho")
_NON_GST = re.compile(r"non[\s_-]*gst", re.IGNORECASE)


def place_of(folder: str, name: str) -> str:
    """The upload page a file that is left out is listed on (#949): the one marketplace its folders or its name mention,
    else your own invoices. Only where the file is shown; what a file is, and whether it is read, never rests on a name."""
    said = f"{folder}/{name}".casefold()
    named = [m for m in MARKETPLACES if m in said]
    if len(named) == 1:
        return named[0]
    return "own_invoices_excel" if name.lower().endswith((".csv", ".xlsx", ".xls")) else "own_invoices_pdf"


def says_non_gst(folder: str, name: str) -> bool:
    """The seller filed it under a name such as "Non-GST". Asked only about a scan nothing can read (#949)."""
    return _NON_GST.search(f"{folder}/{name}") is not None


def _is_photo(data: bytes) -> bool:
    return data.startswith(PHOTO_MAGICS) or data[HEIC_AT:].startswith(HEIC_BRANDS)


def _section_of(data: bytes, pdf_kind: PdfKind | None = None) -> tuple[str | None, str | None]:
    """(section, None) when exactly one report matches the content, else (None, reason code)."""
    if data.startswith(PDF_MAGIC):
        if pdf_kind is not None and (kind := pdf_kind(data)) is not None:
            return None, kind
        return "own_invoices_pdf", None
    if _is_photo(data):
        return None, "photo"
    if data.startswith(OLE_MAGIC):
        return None, "old_excel"
    xlsx = _is_xlsx(data)
    if xlsx and _is_meesho_list(data):
        return "meesho", None  # #903: Meesho's Tax_invoice_details list, read for its document numbers only
    if xlsx and (market := marketplace_of(data)):
        return market, None  # #910: the marketplace's own GSTR-1 summary, compared with the sales and never added
    if data.startswith(ZIP_MAGICS) and not xlsx:
        return None, "not_a_report"  # another Office file or a zip we did not open
    if not xlsx and (data.startswith(b"\xfe\xff") or data.startswith(b"\xff\xfe") and not data.startswith(UTF32_LE_BOM)):
        return None, "utf16"  # what Excel's "Unicode Text" makes; said in words, not as "not a report"
    if not xlsx and (b"\x00" in data[:4096]):
        return None, "not_a_report"  # binary: an image or anything else
    readers = [r for s in SECTIONS if s != "own_invoices_pdf" for r in readers_for(s)]
    try:
        tables = _tables(data, readers, xlsx)
    except FileRejected:
        return None, "unreadable"
    if tables is None:
        side = recognise("content.xlsx", data)
        return None, side if side in SIDE_FILES else "no_match"
    sections = {r.section for t in tables for r in readers if _sheet_ok(r, t) and r.detect(t)}
    if not sections:
        side = recognise("content.xlsx" if xlsx else "content.csv", data)
        return None, side if side in SIDE_FILES else "no_match"
    if len(sections) > 1:
        return None, "ambiguous"
    return next(iter(sections)), None


def _tables(data: bytes, readers: list, xlsx: bool):
    """The tables to ask the readers about. A workbook is read sheet by sheet, only the sheets some reader names (a
    Help sheet is not read); one with a single sheet is read whatever it is called; several unnamed sheets give
    None (nothing to go on). Text is read as a CSV, under a made-up name: the real name is never consulted."""
    if not xlsx:
        return [read_head(data, "content.csv", rows=HEADER_ROWS)]
    names = sheet_names(data)
    wanted = [s for s in names if any(_same(getattr(r, "sheet", None), s) for r in readers)]
    if wanted:
        return [read_head(data, "content.xlsx", sheet=s, rows=HEADER_ROWS) for s in wanted]
    if len(names) == 1:
        return [read_head(data, "content.xlsx", sheet=names[0], rows=HEADER_ROWS)]
    return None


def _same(a: str | None, b: str | None) -> bool:
    return a is not None and b is not None and a.strip().lower() == b.strip().lower()


def _is_meesho_list(data: bytes) -> bool:
    try:
        return "invoice_info" in {s.strip().casefold() for s in sheet_names(data)}
    except FileRejected:
        return False


def _sheet_ok(reader, table) -> bool:
    """The reading step's own rule for a reader's sheet (reading._sheet_ok), kept in step by a test."""
    wanted = getattr(reader, "sheet", None)
    return wanted is None or _same(wanted, table.sheet) or bool(getattr(reader, "any_sheet", False))


__all__ = ["BundleFile", "BundleRefused", "Limits", "Outcome", "REASONS", "REFUSALS", "classify", "limits_on",
           "open_bundle"]
