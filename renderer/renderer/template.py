"""The invoice-draft template (render input v1). A plain placeholder: the Junior styles it
later. The fields follow team/gst/document-fields.md §1 so far as a draft has them.

Every value printed comes from the render input, and every one goes through `_t`, which
HTML-escapes it and refuses anything that is not a string. Nothing from the input is
ever placed in an attribute, a URL, a style or a tag name, so a field holding
`<img src=...>` or `url(...)` prints as text. The renderer also fetches nothing
(handler.DenyAllFetcher), so this is the second of two locks, not the only one.

Render input v1, template "invoice-draft" (written by app.modules.sales.preview):

    {"v": 1, "template": "invoice-draft",
     "seller": {"name", "trade_name"?, "gstin"?, "address": [str], "state"},
     "buyer": {"name"?, "gstin"?, "address": [str], "state"?} | null,
     "ship_to": {"name"?, "address": [str], "state"?} | null,
     "doc_date"?, "place_of_supply"?, "reverse_charge",
     "lines": [{"no", "description", "hsn"?, "quantity", "uqc", "mrp"?, "unit_price", "gross"?, "discount"?,
                "discount_percent"?, "taxable"?, "rate"?, "taxes"?: [{"component", "rate", "amount"}], "total"?}],
     "charges": [{"label", "amount"}], "invoice_discount"?,
     "totals": {"taxable", "taxes": [{"component", "amount"}], "round_off"?, "total",
                "in_words"} | null,
     "blocks"?: [str],  # what still stops a finalize, printed under "Before you can finalize"
     "note"?}

Amounts arrive as decimal strings already formatted; the template never does arithmetic.
"""

import html

MAX_TEXT = 500
MAX_LINES = 200
MAX_LIST = 50

STYLE = """
@page { size: A4; margin: 12mm }
body { font-family: "Noto Sans", "Noto Sans Devanagari", "Noto Sans Bengali"; font-size: 8pt; color: #000;
  overflow-wrap: break-word }
h1 { font-size: 14pt; margin: 0 0 2mm }
.draft { border: 1pt solid #000; padding: 1.5mm; font-size: 7pt; text-align: center; margin-bottom: 3mm }
.parties { width: 100%; border-collapse: collapse; margin-bottom: 3mm }
.parties td { vertical-align: top; width: 50%; padding: 1mm; overflow-wrap: anywhere }
td.n { text-align: right; white-space: nowrap }
.totals { margin-top: 3mm; width: 60%; margin-left: 40%; border-collapse: collapse }
.totals td { padding: 0.8mm }
.note { margin-top: 4mm; font-style: italic }
.blocks { margin-top: 4mm; border: 0.5pt solid #000; padding: 1.5mm }
"""


def _t(value, *, optional: bool = True) -> str:
    """One field, escaped. None prints as nothing; anything but a string is refused."""
    if value is None and optional:
        return ""
    if not isinstance(value, str):
        raise ValueError("render input fields must be strings")
    if len(value) > MAX_TEXT:
        raise ValueError("render input field too long")
    return html.escape(value, quote=True)


def _list(value, limit: int = MAX_LIST) -> list:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("render input list invalid or too long")
    return value


def _obj(value) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("render input object expected")
    return value


def _party(title: str, p: dict | None) -> str:
    if p is None:
        return f"<td><b>{_t(title)}</b><br>Not chosen yet</td>"
    rows = [f"<b>{_t(title)}</b>"]
    if p.get("name"):
        rows.append(f"<b>{_t(p.get('name'))}</b>")
    if p.get("trade_name"):
        rows.append(_t(p.get("trade_name")))
    rows += [_t(line) for line in _list(p.get("address"), 6)]
    if p.get("state"):
        rows.append(f"State: {_t(p.get('state'))}")
    rows.append(f"GSTIN: {_t(p.get('gstin')) or 'Unregistered'}")
    return "<td>" + "<br>".join(rows) + "</td>"


def _bill_ship(buyer: dict | None, ship: dict | None) -> str:
    """Bill to and Ship to side by side, two cells of one row (#759; under each other before, #444). Without a ship-to
    (the customer collects, or there is no delivery address) Bill to takes the whole row and the page claims no other."""
    if ship is None:
        return _party("Bill to", buyer).replace("<td>", '<td colspan="2">', 1)
    rows = ["<b>Ship to</b>"]
    if ship.get("name"):  # #452: who the goods go to
        rows.append(f"<b>{_t(ship.get('name'))}</b>")
    rows += [_t(line) for line in _list(ship.get("address"), 6)]
    if ship.get("state"):
        rows.append(f"State: {_t(ship.get('state'))}")
    return _party("Bill to", buyer) + "<td>" + "<br>".join(rows) + "</td>"


# The line table both invoice templates print (#450, council 2026-11-26): every money column says which side of GST it
# is on. MRP is the tax-inclusive price on the pack, printed lighter and never totalled; Value is Rate x Qty before
# discount (CGST Rule 46(j)); the tax cell keeps one row per component with its rate (Rule 46(l), (m)).
LINE_HEAD = [
    ("#", ""), ("Description", ""), ("HSN", ""), ("Qty", ""), ("MRP", "incl. GST"), ("Rate", "excl. GST"),
    ("Value", "Rate × Qty"), ("Discount", "on value"),
]
TAX_HEAD = [("Taxable value", ""), ("Tax", "rate and amount"), ("Total", "")]
LINE_STYLE = """
table.lines { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums }
table.lines thead { display: table-header-group }
table.lines tr { page-break-inside: avoid }
table.lines th { border: 0.5pt solid #555; padding: 1mm 0.8mm; background: #eee; font-size: 7.5pt; text-align: left;
  vertical-align: bottom }
table.lines th.n { text-align: right }
table.lines th:nth-child(2) { width: 27% }
table.lines th small { display: block; font-weight: normal; color: #444; font-size: 6.5pt }
table.lines td { border: 0.5pt solid #555; padding: 1mm 0.8mm; vertical-align: top }
table.lines td.n { text-align: right; white-space: nowrap }
table.lines td:nth-child(2) { overflow-wrap: anywhere }  /* a long product name wraps in its column */
table.lines td.mrp { color: #555 }
table.lines td.tax { white-space: nowrap; text-align: right; font-size: 7.5pt }
"""
DASH = "–"


def _head(with_tax: bool) -> str:
    cols = LINE_HEAD + (TAX_HEAD if with_tax else [])
    cells = []
    for i, (label, hint) in enumerate(cols):
        cls = ' class="n"' if i == 0 or i >= 3 else ""
        cells.append(f"<th{cls}>{label}" + (f"<small>{hint}</small>" if hint else "") + "</th>")
    return "<thead><tr>" + "".join(cells) + "</tr></thead>"


def _discount(ln: dict) -> str:
    """'50% / 175.00' when the line's discount was a percent, else the amount; '' when there is none."""
    amount, percent = _t(ln.get("discount")), _t(ln.get("discount_percent"))
    if percent and amount:
        return f"{percent}% / {amount}"
    return amount or (f"{percent}%" if percent else "")


def _tax_cell(ln: dict) -> str:
    return "<br>".join(
        f"{_t(x.get('component'), optional=False)} {_t(x.get('rate'), optional=False)}%: "
        f"{_t(x.get('amount'), optional=False)}"
        for x in map(_obj, _list(ln.get("taxes"), 4)) if x is not None
    )


def _line(ln: dict, with_tax: bool) -> str:
    ln = _obj(ln) or {}
    cells = [
        f'<td class="n">{_t(ln.get("no"), optional=False)}</td>',
        f"<td>{_t(ln.get('description'), optional=False)}</td>",
        f"<td>{_t(ln.get('hsn'))}</td>",
        f'<td class="n">{_t(ln.get("quantity"), optional=False)} {_t(ln.get("uqc"))}</td>',
        f'<td class="n mrp">{_t(ln.get("mrp")) or DASH}</td>',
        f'<td class="n">{_t(ln.get("unit_price"), optional=False)}</td>',
        f'<td class="n">{_t(ln.get("gross"))}</td>',
        f'<td class="n">{_discount(ln)}</td>',
    ]
    if with_tax:
        cells += [f'<td class="n">{_t(ln.get("taxable"))}</td>', f'<td class="tax">{_tax_cell(ln)}</td>',
                  f'<td class="n">{_t(ln.get("total"))}</td>']
    return "<tr>" + "".join(cells) + "</tr>"


def _lines_table(lines: list, with_tax: bool) -> str:
    return ('<table class="lines">' + _head(with_tax) + "<tbody>"
            + "".join(_line(ln, with_tax) for ln in lines) + "</tbody></table>")


def render_htmls(doc: dict) -> list[str]:
    """The page sets for one render input: one per invoice copy (#454) for a finalized invoice that asks for copies,
    else one."""
    if isinstance(doc, dict) and doc.get("template") == "invoice-document":
        from .document_template import render_copies  # imports this module's helpers

        return render_copies(doc)
    return [render_html(doc)]


def resources(doc: dict) -> dict[str, tuple[bytes, str]]:
    """In-memory files the page may name (#601: an invoice document's signature picture), checked; else none."""
    if isinstance(doc, dict) and doc.get("template") == "invoice-document":
        from .document_template import resources as document_resources  # imports this module's helpers

        return document_resources(doc)
    if isinstance(doc, dict) and doc.get("template") == "stock-statement":
        from .stock_template import resources as stock_resources  # imports this module's helpers

        return stock_resources(doc)
    return {}


def render_html(doc: dict) -> str:
    """The whole page for one render input. Raises ValueError on a malformed input."""
    if isinstance(doc, dict) and doc.get("template") == "gstr3b-worksheet":
        from .worksheet_template import render_html as render_worksheet  # imports this module's helpers

        return render_worksheet(doc)
    if isinstance(doc, dict) and doc.get("template") == "invoice-document":
        from .document_template import render_html as render_document  # imports this module's helpers

        return render_document(doc)
    if isinstance(doc, dict) and doc.get("template") == "stock-statement":
        from .stock_template import render_html as render_stock  # imports this module's helpers

        return render_stock(doc)
    if _obj(doc) is None or doc.get("v") != 1 or doc.get("template") != "invoice-draft":
        raise ValueError("not an invoice-draft render input v1")
    totals = _obj(doc.get("totals"))
    lines = _list(doc.get("lines"), MAX_LINES)
    out = [
        '<!doctype html><html lang="en"><meta charset="utf-8">',
        f"<style>{STYLE}{LINE_STYLE}</style><body>",
        "<h1>Draft, not a tax invoice</h1>",
        '<div class="draft">No invoice number until you finalize. Do not give this to a customer as an invoice.</div>',
        '<table class="parties"><tr>',
        _party("Seller", _obj(doc.get("seller"))),
        _bill_ship(_obj(doc.get("buyer")), _obj(doc.get("ship_to"))),
        "</tr></table>",
        "<p>",
        f"Date: {_t(doc.get('doc_date')) or 'not set'}<br>",
        f"Place of supply: {_t(doc.get('place_of_supply')) or 'not known yet'}<br>",
        f"Reverse charge: {_t(doc.get('reverse_charge')) or 'No'}",
        "</p>",
    ]
    out.append(_lines_table(lines, totals is not None))
    rows = [(_t(c.get("label"), optional=False), _t(c.get("amount"), optional=False))
            for c in map(_obj, _list(doc.get("charges"), 20)) if c is not None]
    if doc.get("invoice_discount") not in (None, "0", "0.00"):
        rows.append(("Invoice discount", _t(doc.get("invoice_discount"))))
    if totals is not None:
        rows.append(("Taxable value", _t(totals.get("taxable"), optional=False)))
        rows += [(_t(x.get("component"), optional=False), _t(x.get("amount"), optional=False))
                 for x in map(_obj, _list(totals.get("taxes"), 4)) if x is not None]
        if totals.get("round_off"):
            rows.append(("Round off", _t(totals.get("round_off"))))
        rows.append(("<b>Total</b>", f"<b>{_t(totals.get('total'), optional=False)}</b>"))
    if rows:
        out.append('<table class="totals">' + "".join(
            f'<tr><td>{label}</td><td class="n">{amount}</td></tr>' for label, amount in rows) + "</table>")
    if totals is not None and totals.get("in_words"):
        out.append(f"<p>Amount in words: {_t(totals.get('in_words'))}</p>")
    blocks = [_t(b, optional=False) for b in _list(doc.get("blocks"))]
    if blocks:
        out.append('<div class="blocks"><b>Before you can finalize</b><ul>'
                   + "".join(f"<li>{b}</li>" for b in blocks) + "</ul></div>")
    if doc.get("note"):
        out.append(f'<p class="note">{_t(doc.get("note"))}</p>')
    out.append("</body></html>")
    return "".join(out)
