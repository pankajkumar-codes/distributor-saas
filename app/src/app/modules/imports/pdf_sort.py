"""What a PDF in a zip of reports is, said while the zip is sorted (#946): a bill made out to the business, a marketplace's
own invoice for an order, or neither (then it goes to the own-invoice reader, which decides as it always has).

The same two readings, in the same order, as `reading.read_pdf`, so a file is never left out here that reading would have
added to the returns. Nothing from a PDF is kept but this answer.

Each PDF is opened in the sandbox, so a zip of many takes time. Past `SORT_SECONDS` the rest are listed as own invoices
without a look, and reading them says what they are.
"""

import time
from collections.abc import Callable
from datetime import date

from app.modules.business.interface import business_card
from app.modules.refdata import value_on
from platform_common.uow import UnitOfWork

from .pdf import PdfRefused
from .pdf.sandbox import SandboxUnavailable, read_sandboxed
from .reading import MB, _bill_kind, _fee_pans, not_a_sale, pdf_limits

SORT_SECONDS = 240


def pdf_kind(uow: UnitOfWork, today: date) -> Callable[[bytes], str | None]:
    """The question `bundle.classify` asks of each PDF, for this business."""
    limits = pdf_limits(uow.tx, today)
    hsn = value_on(uow.tx, "hsn.pattern", today).pattern
    memory = int(value_on(uow.tx, "imports.pdf.max_memory_mb", today)) * MB
    card = business_card(uow.tx, [uow.principal.business_id])
    own_gstin = card[0].gstin if card else None
    pans = _fee_pans(uow, today)
    until = time.monotonic() + SORT_SECONDS

    def kind(pdf: bytes) -> str | None:
        if time.monotonic() >= until:
            return None
        try:
            read = read_sandboxed(pdf, limits, hsn, max_memory_bytes=memory)
        except PdfRefused as refused:
            return _bill_kind(pdf, limits, hsn, memory, own_gstin, pans) if refused.code == "ambiguous_split" else None
        except SandboxUnavailable:
            return None
        if read.unreadable_pages or not read.invoices:
            return None  # a scan: reading says so on its card, where the seller sees it
        return not_a_sale(read.invoices, own_gstin, pans)

    return kind
