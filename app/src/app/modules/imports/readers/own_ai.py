"""The seller's own sales invoices read by AI and checked by the seller, one invoice at a time (#732).

Nothing the AI read is staged as read. The seller confirms each invoice on the review screen with the values they
checked; `own_ai.confirm` writes those values as a one-invoice table in the Excel template's columns, on a sheet named
`AI`, and stages it with this reader. So the hold rules, the confirm gate and the documents are the Excel template's,
and the run is kept apart from Excel and PDF uploads by its report type (`invoices_ai`), as the cross-check expects.

Verified (refdata `imports.profile.own_invoices_ai_v1.verified`) because every row is one the seller checked field by
field, in our own columns. It is registered under the own-invoice PDF section, because the AI file is a PDF or a
picture of the seller's own invoices; its sheet name keeps it from ever claiming a table the PDF reader made.
"""

import dataclasses

from ..parsing import MappingProfile
from .own_excel import COLUMNS, DEDUP, OwnExcelReader

SHEET = "AI"


class OwnAiReader(OwnExcelReader):
    id = "own_invoices_ai_v1"
    section = "own_invoices_pdf"
    report_type = "invoices_ai"
    any_sheet = False  # only the table own_ai.confirm makes, never an uploaded workbook

    def __init__(self):
        super().__init__()
        self.sheet = SHEET

    def profile(self) -> MappingProfile:
        base = super().profile()
        return dataclasses.replace(
            base, report_type=self.report_type, version="1", fields=tuple(c.spec for c in COLUMNS), dedup_key=DEDUP,
            verified=True,  # each row was checked and confirmed by the seller on the review screen (#732)
            notes="Own sales invoices read by AI and confirmed one by one by the seller (#732).")
