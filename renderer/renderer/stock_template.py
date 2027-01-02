"""The stock-statement template (render input v1, #989): a business's stock list for a company's super stockist.

    {"v": 1, "template": "stock-statement",
     "seller": {"name": str, "lines": [str], "gstin": str | null},
     "title": str, "subtitle": [str],
     "columns": [str] (7), "rows": [[str] (7)],     # code, product, company, HSN, unit, MRP, in stock
     "notes": [str],
     "logo"?: {"type": "image/png" | "image/jpeg", "data": base64 str}}

The header is the invoice's (#613): the logo at the left, at most 18 mm tall and 50 mm wide, beside the business's
name, address and GSTIN; with no logo the header starts with the name. The table's heading repeats on every page.
Every value is a string, goes through `_t` (escaped, nothing placed in an attribute or style), and the template does no
arithmetic: quantities and MRPs arrive as formatted decimal text, so the PDF shows what the Excel file shows.
"""

from .document_template import LOGO_URL, logo_image
from .template import MAX_LIST, _list, _obj, _t

MAX_ROWS = 1000  # catalog.stock_file.MAX_ROWS
COLUMNS = 7
NUMERIC = (5, 6)  # MRP and in stock, right-aligned

STYLE = """
@page { size: A4; margin: 12mm; @bottom-right { content: "Page " counter(page) " of " counter(pages); font-size: 7pt } }
body { font-family: "Noto Sans", "Noto Sans Devanagari", "Noto Sans Bengali"; font-size: 8pt; color: #000;
  overflow-wrap: break-word }
.head { border-collapse: collapse; margin-bottom: 3mm }
.head td { vertical-align: middle; padding: 0 3mm 0 0 }
.head td.logo img { display: block; max-height: 18mm; max-width: 50mm; width: auto; height: auto }
.name { font-size: 14pt; font-weight: bold }
h1 { font-size: 11pt; margin: 2mm 0 1mm }
.sub { margin: 0 0 0.5mm }
table.stock { width: 100%; border-collapse: collapse; margin-top: 2mm }
table.stock thead { display: table-header-group }
table.stock th, table.stock td { border: 0.5pt solid #555; padding: 0.8mm 1mm; vertical-align: top; text-align: left }
table.stock tr { page-break-inside: avoid }
table.stock .n { text-align: right; white-space: nowrap }
.notes { margin-top: 3mm; font-size: 7pt }
"""


def _cell(value, i: int, tag: str = "td") -> str:
    cls = ' class="n"' if i in NUMERIC else ""
    return f"<{tag}{cls}>{_t(value, optional=tag == 'td')}</{tag}>"


def render_html(doc: dict) -> str:
    """The whole page for one render input. Raises ValueError on a malformed input."""
    if _obj(doc) is None or doc.get("v") != 1 or doc.get("template") != "stock-statement":
        raise ValueError("not a stock-statement render input v1")
    seller = _obj(doc.get("seller")) or {}
    columns = _list(doc.get("columns"), COLUMNS)
    if len(columns) != COLUMNS:
        raise ValueError("a stock statement has seven columns")
    who = [f'<div class="name">{_t(seller.get("name"), optional=False)}</div>']
    who += [f"<div>{_t(line, optional=False)}</div>" for line in _list(seller.get("lines"), 6)]
    if seller.get("gstin"):
        who.append(f"<div>GSTIN: {_t(seller.get('gstin'))}</div>")
    logo = f'<td class="logo"><img src="{LOGO_URL}" alt="Logo"></td>' if logo_image(doc) is not None else ""
    out = [
        '<!doctype html><html lang="en"><meta charset="utf-8">',
        f"<style>{STYLE}</style><body>",
        f'<table class="head"><tr>{logo}<td>{"".join(who)}</td></tr></table>',
        f"<h1>{_t(doc.get('title'), optional=False)}</h1>",
    ]
    out += [f'<p class="sub">{_t(line, optional=False)}</p>' for line in _list(doc.get("subtitle"), MAX_LIST)]
    out.append('<table class="stock"><thead><tr>' + "".join(_cell(c, i, "th") for i, c in enumerate(columns))
               + "</tr></thead><tbody>")
    rows = _list(doc.get("rows"), MAX_ROWS)
    for row in rows:
        cells = _list(row, COLUMNS)
        if len(cells) != COLUMNS:
            raise ValueError("each stock row has seven cells")
        out.append("<tr>" + "".join(_cell(c, i) for i, c in enumerate(cells)) + "</tr>")
    if not rows:
        out.append(f'<tr><td colspan="{COLUMNS}">No products match.</td></tr>')
    out.append("</tbody></table>")
    notes = [_t(n, optional=False) for n in _list(doc.get("notes"), MAX_LIST)]
    if notes:
        out.append('<div class="notes">' + "".join(f"<p>{n}</p>" for n in notes) + "</div>")
    out.append("</body></html>")
    return "".join(out)


def resources(doc: dict) -> dict[str, tuple[bytes, str]]:
    """The logo under LOGO_URL, only when the input has one."""
    found = logo_image(doc)
    return {} if found is None else {LOGO_URL: (found[1], found[0])}
