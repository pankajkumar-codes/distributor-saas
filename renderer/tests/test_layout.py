"""The invoice-document page layout (#759): the seller's name and GSTIN at the top beside the logo, Bill to and Ship to
side by side, a "Made with Kartaa" line in every page footer, up to 15 items with the totals and the signatory on page 1,
and later pages holding only the items table. Pictures (logo, signature) shrink to fit their space and are never cut.

The page-count tests lay out real PDFs with the bundled WeasyPrint and fonts, so they say what a customer gets."""

import base64
import re
from pathlib import Path

from renderer import document_template, template

from test_document_template import NOTE, full_doc
from test_logo import png as logo_png
from test_signature import INVOICE_COPIES, NOTE_COPIES, png as signature_png

MM = 96 / 25.4  # WeasyPrint lays out in CSS pixels
SHIP_TO = {"name": "Ghosh Godown", "address": ["3 Godown Road", "Siliguri 734001"], "state": "West Bengal (19)"}
SELLER = {"name": "Vaashi Essentials Private Limited", "trade_name": "Vaashi Essentials", "gstin": "19AAPFU0939F1ZS",
          "pan": "AAPFU0939F", "address": ["12 Park Street, 2nd Floor", "Kolkata 700016"], "state": "West Bengal (19)"}
QR = ["".join("1" if (x * 7 + y * 3) % 5 < 2 else "0" for x in range(41)) for y in range(41)]


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def busy(n: int, **over) -> dict:
    """An invoice with n items and everything that takes room: logo, signature, ship to, UPI QR, bank details, due date."""
    line = full_doc()["lines"][0]
    lines = [{**line, "no": str(i + 1), "description": f"Face cream 50 g, shade {i + 1}"} for i in range(n)]
    return full_doc(**{
        "practice": False, "number": "INV/26-12/000001", "due_date": "2027-01-10", "seller": SELLER, "ship_to": SHIP_TO,
        "lines": lines, "logo": {"type": "image/png", "data": _b64(logo_png())},
        "signature": {"type": "image/png", "data": _b64(signature_png())},
        "upi": {"id": "vaashi@okhdfc", "name": "Vaashi", "amount": "2478.00", "reference": "INV/26-12/000001", "qr": QR},
        "banks": [{"account_name": "Vaashi Essentials Private Limited", "account_number": "001234567890123456",
                   "ifsc": "ABCD0123456", "bank_name": "Test Bank", "branch": "Park Street", "account_type": "Current"}],
        **over,
    })  # fmt: skip


def _walk(box):
    yield box
    for child in getattr(box, "children", []) or []:
        yield from _walk(child)


def _layout(d: dict):
    from renderer import handler

    return handler.joined(template.render_htmls(d), handler.DenyAllFetcher(template.resources(d)))


def _texts(page) -> str:
    return " ".join(b.text for b in _walk(page._page_box) if getattr(b, "text", None))


def test_the_header_names_the_seller_beside_the_logo_then_the_document_details():
    html = template.render_htmls(busy(1))[0]
    head = html[html.index('<table class="head">'):html.index("</table>", html.index('<table class="head">'))]
    order = [document_template.LOGO_URL, '<div class="sname">Vaashi Essentials Private Limited</div>',
             "Vaashi Essentials", "GSTIN: 19AAPFU0939F1ZS", "PAN: AAPFU0939F", "12 Park Street, 2nd Floor, Kolkata 700016",
             "Invoice number: INV/26-12/000001", "Date: 18-Nov-2026",
             "Due date: 10-Jan-2027", "Place of supply: West Bengal (19)", "Reverse charge: No"]
    at = [head.index(x) for x in order]
    assert at == sorted(at)
    assert html.index("TAX INVOICE") < html.index("Vaashi Essentials Private Limited")  # the title still comes first


def test_bill_to_and_ship_to_sit_side_by_side():
    html = template.render_htmls(busy(1))[0]
    start = html.index('<table class="parties">')
    cells = html[start:html.index("</table>", start)].split("<td>")[1:]
    assert len(cells) == 2
    assert cells[0].startswith("<b>Bill to</b>") and "Ship to" not in cells[0]
    assert cells[1].startswith("<b>Ship to</b><br><b>Ghosh Godown</b><br>3 Godown Road")
    plain = template.render_htmls(busy(1, ship_to=None))[0]
    assert '<td colspan="2"><b>Bill to</b>' in plain and "Ship to" not in plain  # no delivery address is claimed


def test_every_page_footer_says_made_with_kartaa_and_names_the_document():
    for note, copies, words, number in (
        (None, INVOICE_COPIES, "Invoice made with", "Invoice number: INV/26-12/000001"),
        (NOTE, NOTE_COPIES, "Credit note made with", "Credit note number: INV/26-12/000001"),
        ({**NOTE, "kind": "debit_note"}, NOTE_COPIES, "Debit note made with", "Debit note number: INV/26-12/000001"),
    ):
        document = _layout(busy(60, note=note, upi=None, copies=copies))
        assert len(document.pages) > len(copies)
        for page in document.pages:
            text = _texts(page)
            assert text.count(words) == 1 and text.count("www.kartaa.co.in") == 1
            assert number in text


def test_the_kartaa_line_is_only_in_the_footer_and_smaller_than_the_seller():
    page = _layout(busy(1)).pages[0]._page_box
    line = [b for b in _walk(page) if getattr(b, "text", None) and "Invoice made with" in b.text][0]
    seller = [b for b in _walk(page) if getattr(b, "text", None) and b.text.startswith("Vaashi Essentials")][0]
    assert line.position_y > page.margin_top + page.height  # below the page's content area
    assert line.style["font_size"] < seller.style["font_size"]


def test_the_kartaa_drawing_is_the_app_s_and_nothing_is_fetched_for_it():
    from renderer import handler

    kit = Path(__file__).parents[2] / "web" / "src" / "kit"
    for name in ("KartaaMark.tsx", "KartaaWordmark.tsx"):
        paths = re.findall(r'<path [^>]*?d="([^"]+)"', (kit / name).read_text())
        assert paths and all(f'd="{d}"' in document_template.BRAND_ART for d in paths)
    fetcher = handler.DenyAllFetcher({})
    handler.render_pdf(template.render_htmls(full_doc())[0], fetcher)
    assert fetcher.refused == []


def _long(n: int, **over) -> dict:
    """The tightest usual case: a practice page (its warning box), two-line item names, three HSN rows, a charge."""
    d = busy(n, practice=True, copies=INVOICE_COPIES, charges=[{"label": "Freight", "amount": "100.00"}], **over)
    for i, ln in enumerate(d["lines"]):
        ln["description"] = f"MP Keratin B-Complex Hair Masque 300 ml, shade {i + 1}"
    d["hsn_summary"] = [{**d["hsn_summary"][0], "hsn": h} for h in ("33049910", "34011110", "33051090")]
    return d


def test_fifteen_items_fit_on_one_page_with_the_totals_and_the_signatory_in_every_copy():
    for d, copies in ((_long(15), 3), (busy(15, copies=INVOICE_COPIES), 3), (busy(15, practice=True, copies=INVOICE_COPIES), 3),
                      (busy(15, note=NOTE, upi=None, copies=NOTE_COPIES), 2)):
        document = _layout(d)
        assert len(document.pages) == copies
        for page in document.pages:
            text = _texts(page)
            assert "shade 15" in text and "Authorised Signatory" in text and "Tax summary by HSN" in text
            assert ("ABCD0123456" in text) is (d.get("note") is None)


def test_fifteen_items_fit_with_only_the_bank_details_or_only_the_qr():
    for over in ({"upi": None}, {"banks": None}):
        assert len(_layout(_long(15, **over)).pages) == 3


def test_pages_after_the_first_hold_only_the_items_then_the_totals():
    document = _layout(busy(80))
    assert len(document.pages) >= 3
    first = _texts(document.pages[0])
    assert "Vaashi Essentials Private Limited" in first and "Bill to" in first
    for page in document.pages[1:]:
        text = _texts(page)
        assert "Bill to" not in text and "Ship to" not in text and "GSTIN" not in text and "Place of supply" not in text
        assert "Description" in text  # the column headings repeat
    middle = _texts(document.pages[1])
    assert "Authorised Signatory" not in middle and "Amount payable" not in middle
    assert "Authorised Signatory" in _texts(document.pages[-1])


def test_a_continuation_page_holds_more_items_than_the_first():
    document = _layout(busy(80))

    def items(page):
        return sum(1 for b in _walk(page._page_box) if getattr(b, "text", "").startswith("Face cream 50 g, shade"))

    assert items(document.pages[1]) > items(document.pages[0]) >= 15


def _image_box(document):
    for page in document.pages:
        for box in _walk(page._page_box):
            if type(box).__name__ in ("InlineReplacedBox", "BlockReplacedBox"):
                if box.element is not None and box.element.get("alt") == "Signature":
                    return box
    raise AssertionError("no signature picture")


def test_the_signature_shrinks_to_fit_its_space_whole_whatever_its_shape():
    for width, height in ((600, 200), (120, 400), (1600, 60), (16, 8)):
        box = _image_box(_layout(busy(1, signature={"type": "image/png", "data": _b64(signature_png(width, height))})))
        assert box.width <= 60 * MM + 0.5 and box.height <= 12 * MM + 0.5
        assert abs(box.width / box.height - width / height) < 0.05 * width / height  # the whole picture, not stretched
