"""The finalized-invoice template (render input v1, template "invoice-document").

Written by app.modules.sales.document_pdf from the stored, insert-only document, never from
live profile, customer or product data. The fields follow team/gst/document-fields.md §1
(CGST Rule 46) so far as the document has them. A practice document (`practice` true) says so at
the top, in a box and in a PRACTICE watermark on every page: "PRACTICE INVOICE, NOT A TAX
INVOICE". A live one (`practice` false: live numbering, #477, D-121) is the same layout titled
TAX INVOICE, CREDIT NOTE or DEBIT NOTE, with its number labelled as such and no practice marks.

Layout (#450, D-112; #759, D-171): title and copy label; the header, which is the logo, the seller (name in large type,
trade name, GSTIN, PAN, address) and the invoice details; Bill to | Ship to side by side; the line table
(template.LINE_HEAD: # Description HSN Qty MRP Rate Value Discount Taxable value Tax Total, headings repeated on every
page); then, kept together after the last item, the tax summary by HSN and rate, the totals, "Amount payable" in large
type, the amount in words and the signatory block. The rows are dense enough that 15 items and all of that fit on page 1;
later pages hold only the items. The copy label, the document's number, "Made with Kartaa" and "Page x of y"
sit in every page's footer. With `copies` (#454, Rule 48(1)) the same page set is made once per copy label, each
numbered on its own, and the handler joins them into one PDF.

A credit note (#456, CGST Rule 53(1A)) is the same layout with `note`: the title says credit note, the details name
the original invoice's number and date and the reason, the last line reads "Credit amount", and its copies are
NOTE_COPY_LABELS (original and duplicate; the triplicate for the transporter is an invoice rule, Rule 48(1)).
A debit note (#456 part 3) is the same with kind "debit_note": its title says debit note and its last line reads
"Amount payable", since it adds to what the buyer owes.
A cancelled invoice (#468, #456 part 2) carries `cancelled`: every copy gets a CANCELLED box under the title with the
cancel date and reason, and a CANCELLED watermark, so the PDF can't pass for a valid invoice.

    {"v": 1, "template": "invoice-document", "practice": bool,
     "note"?: {"kind": "credit_note" | "debit_note", "original_number": str, "original_date": str, "reason": str},
     "cancelled"?: {"date": str, "reason": str},
     "number": str, "doc_date": str, "due_date"?: str, "copy_label"?: str, "copies"?: [str],
     "seller": {"name", "trade_name"?, "gstin"?, "pan"?, "address": [str], "state"},
     "buyer": {"name"?, "gstin"?, "address": [str], "state"?},
     "ship_to": {"name"?, "address": [str], "state"?} | null,
     "place_of_supply": str, "reverse_charge": str,
     "lines": [{"no", "description", "hsn"?, "quantity", "uqc", "mrp"?, "unit_price", "gross", "discount"?,
                "discount_percent"?, "taxable", "taxes": [{"component", "rate", "amount"}], "total"}],
     "hsn_summary"?: [{"hsn", "rate", "taxable", "taxes": [{"component", "amount"}]}],
     "charges": [{"label", "amount"}], "invoice_discount"?,
     "totals": {"taxable", "taxes": [{"component", "amount"}], "round_off"?, "total", "in_words"},
     "upi"?: {"id", "name", "amount", "reference", "qr": [str]},
     "signature"?: {"type": "image/png" | "image/jpeg", "data": base64 str},
     "logo"?: {"type": "image/png" | "image/jpeg", "data": base64 str}}

An invoice whose UPI details were copied at finalize (#599, payments switched on) carries `upi`: under "Amount
payable" the template draws its QR, `qr` being rows of "0" and "1" (a square, at most QR_MAX modules a side), as SVG
boxes whose coordinates the template counts itself, so no input value reaches an attribute; then "Scan to pay".

Every value is a string, goes through `_t` (escaped, nothing placed in an attribute or style),
and the template does no arithmetic.

The signature (#601, D-138) is the only picture from outside the template: the business's signature picture, printed inside the
signatory block's existing 12 mm space, so the block keeps its size. It is checked here (type, base64, size, and the
file's first bytes matching its type) and never placed in the page: the page names it by the fixed SIGNATURE_URL, and
the handler's fetcher hands out those bytes for that one name and still refuses every other URL. With no signature the
space stays blank and nothing else on the page changes (renderer/tests/test_signature.py).

The logo (#613) is handled the same way under its own fixed LOGO_URL: checked here, printed at the left of the header,
beside the seller's name, at most 18 mm tall and 50 mm wide; with no logo the header starts with the name
(renderer/tests/test_logo.py).
"""

import base64
import binascii

from .template import LINE_STYLE, MAX_LINES, _bill_ship, _lines_table, _list, _obj, _t

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _d(value, *, optional: bool = True) -> str:
    """A stored YYYY-MM-DD date as the app shows it, 28-Nov-2026 (#530); anything else is printed as text, as before."""
    if isinstance(value, str) and len(value) == 10 and value[4] == value[7] == "-" and value.replace("-", "").isdigit():
        month = int(value[5:7])
        if 1 <= month <= 12:
            return f"{value[8:10]}-{_MONTHS[month - 1]}-{value[0:4]}"
    return _t(value, optional=optional)

# Live documents (#477, D-121): Rule 46 tax invoice, Rule 53(1A) credit and debit notes.
LIVE_TITLE = {None: "TAX INVOICE", "credit_note": "CREDIT NOTE", "debit_note": "DEBIT NOTE"}
LIVE_NUMBER_LABEL = {None: "Invoice number", "credit_note": "Credit note number", "debit_note": "Debit note number"}
PRACTICE_TITLE = "PRACTICE INVOICE, NOT A TAX INVOICE"
PRACTICE_NOTICE = (
    "This is a practice document. It is not a tax invoice and its number is not a legal invoice number. "
    "Do not give it to a customer as an invoice."
)
PRACTICE_NOTE_TITLE = "PRACTICE CREDIT NOTE, NOT A TAX DOCUMENT"
PRACTICE_NOTE_NOTICE = (
    "This is a practice document. It is not a credit note under GST and its number is not a legal number. "
    "Do not give it to a customer as a credit note."
)
PRACTICE_DEBIT_TITLE = "PRACTICE DEBIT NOTE, NOT A TAX DOCUMENT"
PRACTICE_DEBIT_NOTICE = (
    "This is a practice document. It is not a debit note under GST and its number is not a legal number. "
    "Do not give it to a customer as a debit note."
)
COPY_LABEL = "Original for Recipient"
# CGST Rule 48(1): a goods invoice is prepared in triplicate, each copy marked (#454). A document's PDF carries
# every copy in `copies`, in this order; each copy is its own page set with its own "Page x of y" (handler.render_pdfs).
# The transporter's copy is last (#776, D-172); the rule fixes each copy's words, not the order of the pages.
COPY_LABELS = ("Original for Recipient", "Triplicate for Supplier", "Duplicate for Transporter")
NOTE_COPY_LABELS = ("Original for Recipient", "Duplicate for Supplier")

# The @page footer strings are fixed text here, never input: CSS content is not escaped by `_t`.
STYLE = """
@page { size: A4; margin: 8mm 9mm 13mm;
  @bottom-left { content: string(copylabel) " · " string(docno); font: 7pt "Noto Sans"; color: #444 }
  @bottom-center { content: "Made with Kartaa · www.kartaa.co.in"; font: 6.5pt "Noto Sans"; color: #666 }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 7pt "Noto Sans"; color: #444 } }
body { font-family: "Noto Sans", "Noto Sans Devanagari", "Noto Sans Bengali"; font-size: 7.5pt; line-height: 1.25;
  color: #000; overflow-wrap: break-word }
.wm { position: fixed; top: 110mm; left: 15mm; width: 160mm; text-align: center; font-size: 80pt; font-weight: bold;
  color: #000; opacity: 0.06; transform: rotate(-35deg) }
.top { width: 100%; border-collapse: collapse; margin-bottom: 1.5mm }
.top td { padding: 0; vertical-align: bottom }
h1 { font-size: 11pt; margin: 0 }
.copy { text-align: right; font-size: 7.5pt; color: #444; string-set: copylabel content() }
.docno { string-set: docno content() }
.cancelled { border: 2pt solid #000; padding: 1.5mm; font-size: 12pt; font-weight: bold; text-align: center;
  margin-bottom: 2mm }
.wm2 { position: fixed; top: 160mm; left: 15mm; width: 160mm; text-align: center; font-size: 70pt; font-weight: bold;
  color: #000; opacity: 0.1; transform: rotate(-35deg) }
.practice { border: 1.5pt solid #000; padding: 1mm; font-weight: bold; text-align: center; margin-bottom: 2mm }
.head { width: 100%; border-collapse: collapse; margin-bottom: 1.5mm; border: 0.5pt solid #555 }
.head td { vertical-align: top; padding: 1.5mm; overflow-wrap: anywhere }
.head td.meta { width: 62mm; border-left: 0.5pt solid #555 }
.sname { font-size: 12pt; font-weight: bold; line-height: 1.2 }
.parties { width: 100%; border-collapse: collapse; margin-bottom: 1.5mm }
.parties td { vertical-align: top; width: 50%; padding: 1.5mm; border: 0.5pt solid #555; overflow-wrap: anywhere }
.end { page-break-inside: avoid; margin-top: 2mm }
.end > table { width: 100%; border-collapse: collapse }
.end > table > tbody > tr > td { vertical-align: top; padding: 0 }
.hsn { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; font-size: 7pt }
.hsn th, .hsn td { border: 0.5pt solid #555; padding: 0.6mm }
.hsn th { background: #eee; text-align: left }
.hsn caption { text-align: left; font-weight: bold; padding-bottom: 0.5mm }
.totals { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums }
.totals td { padding: 0.3mm 1.5mm }
td.n, th.n { text-align: right; white-space: nowrap }
.payable { margin-top: 1mm; border-top: 1pt solid #000; padding-top: 1mm; font-size: 12pt; font-weight: bold;
  text-align: right }
.upi { margin-top: 1.5mm; border-collapse: collapse; page-break-inside: avoid }
.upi td { vertical-align: middle; padding: 0 1.5mm 0 0; font-size: 7pt }
.upi .qrcell { width: 22mm }
.qr { width: 22mm; height: 22mm }
.words { margin: 1.5mm 0 }
.sign { margin-top: 1mm; text-align: right }
.sign .space { height: 12mm }
"""
# #759: denser item rows than the draft's, so 15 items, the totals and the signatory fit on page 1 and later pages hold
# the same rows. Only this template adds it; the draft keeps LINE_STYLE as it is.
DOC_LINE_STYLE = """
table.lines th { padding: 0.6mm 0.6mm; font-size: 7pt; line-height: 1.15 }
table.lines th small { font-size: 6pt }
table.lines td { padding: 0.4mm 0.6mm; line-height: 1.2 }
table.lines td.tax { font-size: 6.5pt; line-height: 1.15 }
"""


# #601: the signature picture. The URL is a fixed name, never input; the fetcher answers it from memory.
SIGNATURE_URL = "kartaa-signature:image"
SIGNATURE_TYPES = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}
SIGNATURE_MAX_BYTES = 100 * 1024  # above business.signature.MAX_BYTES (50 KB since #760): older saved ones still print
# Added to the style only when the page has a signature, so a page without one is unchanged.
SIGNATURE_STYLE = """
.sign .space img { display: block; margin-left: auto; max-height: 12mm; max-width: 60mm; width: auto; height: auto }
"""


# #613: the logo, the same way under its own fixed name. Its cell and style are added only when the page has one.
LOGO_URL = "kartaa-logo:image"
LOGO_MAX_BYTES = 200 * 1024  # above business.logo.MAX_BYTES (100 KB since #760): older saved ones still print
LOGO_STYLE = """
.head td.logo { width: 1%; padding-right: 0; vertical-align: middle }
.head td.logo img { display: block; max-height: 18mm; max-width: 50mm; width: auto; height: auto }
"""


_LOGO_CELL = f'<td class="logo"><img src="{LOGO_URL}" alt="Logo"></td>'


def _picture(doc: dict, key: str, max_bytes: int) -> tuple[str, bytes] | None:
    """(content type, bytes) of the input's picture under `key`, or None when it has none. Raises ValueError on a
    malformed one: an unknown type, bad base64, too large, or bytes that are not the type they claim."""
    if not isinstance(doc, dict) or doc.get(key) is None:
        return None
    pic = _obj(doc.get(key))
    kind, data = pic.get("type"), pic.get("data")
    if kind not in SIGNATURE_TYPES or not isinstance(data, str):
        raise ValueError(f"{key} must be a PNG or JPEG in base64")
    if len(data) > (max_bytes + 2) // 3 * 4:
        raise ValueError(f"{key} too large")
    try:
        image = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(f"{key} is not base64") from None
    if not image or len(image) > max_bytes or not image.startswith(SIGNATURE_TYPES[kind]):
        raise ValueError(f"{key} bytes do not match its type")
    return kind, image


def signature_image(doc: dict) -> tuple[str, bytes] | None:
    """The input's signature picture (#601), checked, or None."""
    return _picture(doc, "signature", SIGNATURE_MAX_BYTES)


def logo_image(doc: dict) -> tuple[str, bytes] | None:
    """The input's logo (#613), checked, or None."""
    return _picture(doc, "logo", LOGO_MAX_BYTES)


def resources(doc: dict) -> dict[str, tuple[bytes, str]]:
    """What the fetcher may hand out for this input: the signature picture under SIGNATURE_URL and the logo under
    LOGO_URL, each only when the input has one."""
    out = {}
    for url, found in ((SIGNATURE_URL, signature_image(doc)), (LOGO_URL, logo_image(doc))):
        if found is not None:
            out[url] = (found[1], found[0])
    return out


def _note(doc: dict) -> dict | None:
    """The note part of the input, or None for an invoice. Credit and debit notes are the known kinds."""
    if doc.get("note") is None:
        return None
    note = _obj(doc.get("note"))
    if note is None or note.get("kind") not in ("credit_note", "debit_note"):
        raise ValueError("unknown note kind")
    return note


def _cancelled(doc: dict, note: dict | None) -> str:
    """The CANCELLED box for a cancelled invoice, else nothing. Only an invoice can be cancelled (D-117)."""
    if doc.get("cancelled") is None:
        return ""
    c = _obj(doc.get("cancelled"))
    if c is None or note is not None:
        raise ValueError("only an invoice can be marked cancelled")
    return (f'<div class="cancelled">CANCELLED on {_d(c.get("date"), optional=False)}:'
            f' {_t(c.get("reason"), optional=False)}</div>')


def _labels(doc: dict) -> tuple[str, ...]:
    return NOTE_COPY_LABELS if _note(doc) is not None else COPY_LABELS


def _copy_label(doc: dict) -> str:
    """The copy this page set is: one of the labels for its kind, never free text (it is also the page footer)."""
    label = doc.get("copy_label") or COPY_LABEL
    if label not in _labels(doc):
        raise ValueError("unknown copy label")
    return label


def render_copies(doc: dict) -> list[str]:
    """One page per copy the input asks for (`copies`, a list of COPY_LABELS), else the single copy in `copy_label`."""
    copies = _list(doc.get("copies"), len(COPY_LABELS)) if isinstance(doc, dict) else []
    if not copies:
        return [render_html(doc)]
    if len(set(copies)) != len(copies) or any(c not in _labels(doc) for c in copies):
        raise ValueError("copies must be distinct copy labels")
    return [render_html({**doc, "copy_label": c, "copies": None}) for c in copies]


def _seller(p: dict | None) -> str:
    """The seller's header cell (#759): the legal name in the largest type on the page, the trade name when it differs,
    the GSTIN and PAN, then the address and state."""
    p = p or {}
    rows = [f'<div class="sname">{_t(p.get("name"))}</div>']
    if p.get("trade_name"):
        rows.append(_t(p.get("trade_name")))
    ids = f"<b>GSTIN: {_t(p.get('gstin')) or 'Unregistered'}</b>"
    if p.get("pan"):
        ids += f" &nbsp; PAN: {_t(p.get('pan'))}"
    rows.append(ids)
    address = ", ".join(_t(line) for line in _list(p.get("address"), 6) if line)
    if address:
        rows.append(address)
    if p.get("state"):
        rows.append(f"State: {_t(p.get('state'))}")
    return '<td class="seller">' + rows[0] + "<br>".join(rows[1:]) + "</td>"


def _hsn_summary(rows: list) -> str:
    """The tax summary by HSN and rate, as the document builder summed it from the stored lines."""
    rows = [r for r in map(_obj, rows) if r is not None]
    if not rows:
        return ""
    heads = []
    for r in rows:
        for x in map(_obj, _list(r.get("taxes"), 4)):
            if x is not None and x.get("component") not in heads:
                heads.append(_t(x.get("component"), optional=False))
    out = ['<table class="hsn"><caption>Tax summary by HSN</caption><tr><th>HSN</th><th class="n">GST rate</th>'
           '<th class="n">Taxable value</th>' + "".join(f'<th class="n">{h}</th>' for h in heads) + "</tr>"]
    for r in rows:
        amounts = {_t(x.get("component"), optional=False): _t(x.get("amount"), optional=False)
                   for x in map(_obj, _list(r.get("taxes"), 4)) if x is not None}
        out.append(f"<tr><td>{_t(r.get('hsn')) or '–'}</td><td class=\"n\">{_t(r.get('rate'), optional=False)}%</td>"
                   f"<td class=\"n\">{_t(r.get('taxable'), optional=False)}</td>"
                   + "".join(f'<td class="n">{amounts.get(h, "–")}</td>' for h in heads) + "</tr>")
    out.append("</table>")
    return "".join(out)


QR_MAX = 177  # the largest QR code, version 40


def _upi(value) -> str:
    """The UPI QR block, or nothing. The QR is drawn from a validated square of "0"/"1" rows: each dark module is a
    1x1 box at a position counted here, inside a white quiet zone of 4 modules."""
    upi = _obj(value)
    if upi is None:
        return ""
    rows = _list(upi.get("qr"), QR_MAX)
    size = len(rows)
    if size < 21 or any(not isinstance(r, str) or len(r) != size or r.strip("01") for r in rows):
        raise ValueError("upi qr must be a square of 0/1 rows")
    boxes = "".join(f"M{x + 4} {y + 4}h1v1h-1z" for y, r in enumerate(rows) for x, c in enumerate(r) if c == "1")
    side = size + 8
    svg = (f'<svg class="qr" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" '
           f'shape-rendering="crispEdges"><rect width="{side}" height="{side}" fill="#fff"/>'
           f'<path fill="#000" d="{boxes}"/></svg>')
    name = _t(upi.get("name"))
    return (f'<table class="upi"><tr><td class="qrcell">{svg}</td><td>'
            f'<b>Scan to pay ₹ {_t(upi.get("amount"), optional=False)} by UPI</b><br>'
            f'to {_t(upi.get("id"), optional=False)}{f" ({name})" if name else ""}<br>'
            f'Reference: {_t(upi.get("reference"), optional=False)}</td></tr></table>')


def render_html(doc: dict) -> str:
    """The whole page for one render input. Raises ValueError on a malformed input."""
    if _obj(doc) is None or doc.get("v") != 1 or doc.get("template") != "invoice-document":
        raise ValueError("not an invoice-document render input v1")
    practice = doc.get("practice")
    if practice is not True and practice is not False:
        raise ValueError("practice must be true or false")
    totals = _obj(doc.get("totals"))
    if totals is None:
        raise ValueError("an invoice needs its totals")
    seller = _obj(doc.get("seller"))
    note = _note(doc)
    debit = note is not None and note.get("kind") == "debit_note"
    cancelled = _cancelled(doc, note)
    signed = signature_image(doc) is not None
    logo = logo_image(doc) is not None
    if note is None:
        title, notice, payable = PRACTICE_TITLE, PRACTICE_NOTICE, "Amount payable"
    elif debit:
        title, notice, payable = PRACTICE_DEBIT_TITLE, PRACTICE_DEBIT_NOTICE, "Amount payable"
    else:
        title, notice, payable = PRACTICE_NOTE_TITLE, PRACTICE_NOTE_NOTICE, "Credit amount"
    kind = None if note is None else note.get("kind")
    number_label = "Practice number" if practice else LIVE_NUMBER_LABEL[kind]
    if not practice:
        title = LIVE_TITLE[kind]
    meta = [f'<span class="docno">{number_label}: {_t(doc.get("number"), optional=False)}</span>',
            f"Date: {_d(doc.get('doc_date'), optional=False)}"]
    if doc.get("due_date") and note is None:
        meta.append(f"Due date: {_d(doc.get('due_date'))}")
    if note is not None:
        meta.append(f"Against invoice: {_t(note.get('original_number'), optional=False)}"
                    f" dated {_d(note.get('original_date'), optional=False)}")
    meta += [f"Place of supply: {_t(doc.get('place_of_supply'), optional=False)}",
             f"Reverse charge: {_t(doc.get('reverse_charge'), optional=False)}"]
    if note is not None:
        meta.append(f"Reason: {_t(note.get('reason'), optional=False)}")
    out = [
        '<!doctype html><html lang="en"><meta charset="utf-8">',
        f"<style>{STYLE}{LINE_STYLE}{DOC_LINE_STYLE}{SIGNATURE_STYLE if signed else ''}"
        f"{LOGO_STYLE if logo else ''}</style><body>",
        '<div class="wm">PRACTICE</div>' if practice else "",
        '<div class="wm2">CANCELLED</div>' if cancelled else "",
        f'<table class="top"><tr><td><h1>{title}</h1></td><td class="copy">{_t(_copy_label(doc))}</td></tr></table>',
        cancelled,
        f'<div class="practice">{notice}</div>' if practice else "",
        f'<table class="head"><tr>{_LOGO_CELL if logo else ""}{_seller(seller)}'
        f'<td class="meta">{"<br>".join(meta)}</td></tr></table>',
        '<table class="parties"><tr>',
        _bill_ship(_obj(doc.get("buyer")), _obj(doc.get("ship_to"))),
        "</tr></table>",
        _lines_table(_list(doc.get("lines"), MAX_LINES), True),
    ]
    rows = [(_t(c.get("label"), optional=False), _t(c.get("amount"), optional=False))
            for c in map(_obj, _list(doc.get("charges"), 20)) if c is not None]
    if doc.get("invoice_discount") not in (None, "0", "0.00"):
        rows.append(("Invoice discount", _t(doc.get("invoice_discount"))))
    rows.append(("Taxable value", _t(totals.get("taxable"), optional=False)))
    rows += [(_t(x.get("component"), optional=False), _t(x.get("amount"), optional=False))
             for x in map(_obj, _list(totals.get("taxes"), 4)) if x is not None]
    if totals.get("round_off"):
        rows.append(("Round off", _t(totals.get("round_off"))))
    rows.append(("<b>Total</b>", f"<b>{_t(totals.get('total'), optional=False)}</b>"))
    totals_html = '<table class="totals">' + "".join(
        f'<tr><td>{label}</td><td class="n">{amount}</td></tr>' for label, amount in rows) + "</table>"
    summary = _hsn_summary(_list(doc.get("hsn_summary"), MAX_LINES))
    out.append('<div class="end"><table><tr>'
               f'<td style="width: 58%">{summary}</td><td style="width: 4%"></td>'
               f'<td style="width: 38%">{totals_html}'
               f'<div class="payable">{payable} ₹ {_t(totals.get("total"), optional=False)}</div>'
               f'{"" if note is not None or cancelled else _upi(doc.get("upi"))}</td>'
               "</tr></table>")
    if totals.get("in_words"):
        out.append(f'<p class="words">Amount in words: {_t(totals.get("in_words"))}</p>')
    name = _t((seller or {}).get("name"))
    space = f'<img src="{SIGNATURE_URL}" alt="Signature">' if signed else ""
    out.append(f'<div class="sign">For {name}<div class="space">{space}</div>Authorised Signatory</div></div>')
    out.append("</body></html>")
    return "".join(out)
