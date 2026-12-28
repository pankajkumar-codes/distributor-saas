"""The free reader: the PDF's own text layer (R1-M6 S1). Pages with no text are reported, not guessed at;
reading them is the OCR reader's job (S4)."""

import re

from .extract import assemble, read_page
from .interface import Limits, PdfRefused, ReadResult
from .layout import read_rows


class TextLayerReader:
    id = "pdf_text_v1"

    def __init__(self, hsn_pattern: re.Pattern, *, supplier_bill: bool = False):
        """`hsn_pattern`: refdata `hsn.pattern`, passed in by the caller so this reader stays free of the database.
        `supplier_bill` (#851): a purchase bill, where a page that repeats the title continues the bill (see
        `assemble`), and pages that still cannot be split give no invoice instead of refusing the file: the bill then
        goes to the AI reader or becomes a draft to type in, never a rejected upload."""
        self._hsn = hsn_pattern
        self._supplier_bill = supplier_bill

    def read(self, pdf: bytes, limits: Limits) -> ReadResult:
        pages = read_rows(pdf, limits)
        facts = [read_page(n, rows, self._hsn, self._supplier_bill) for n, rows in enumerate(pages, start=1) if rows is not None]
        unreadable = tuple(n for n, rows in enumerate(pages, start=1) if rows is None)
        try:
            docs = tuple(assemble(facts, limits.max_documents, repeated_title_ok=self._supplier_bill))
        except PdfRefused as refused:
            if not (self._supplier_bill and refused.code in ("ambiguous_split", "too_many_documents")):
                raise
            docs = ()
        return ReadResult(docs, unreadable, len(pages))
