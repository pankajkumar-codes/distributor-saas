"""The stock-statement template (#989): the business's header (logo, name, address, GSTIN), then one row per product,
every value escaped, bounded input, and a real PDF from WeasyPrint. Made-up data."""

import base64

import pytest

from renderer import stock_template, template
from renderer.document_template import LOGO_URL

from test_logo import png


def doc(**over):
    base = {
        "v": 1, "template": "stock-statement",
        "seller": {"name": "Demo Distributors", "lines": ["1 Demo Road", "Kolkata 700001", "West Bengal"],
                   "gstin": "19DEMOB5678B1Z1"},
        "title": "Stock statement", "subtitle": ["Made on 27 Oct 2026, 06:30 PM IST", "Company: Demo Cosmetics"],
        "columns": ["Code", "Product", "Company", "HSN", "Unit", "MRP (₹)", "In stock"],
        "rows": [["DC-1", "Hair oil 100 ml", "Demo Cosmetics", "3305", "PCS", "120.00", "12"],
                 ["DC-2", "Face wash", "Demo Cosmetics", "", "PCS", "", "0"]],
        "notes": ["Stock as recorded in Kartaa."],
    }  # fmt: skip
    return {**base, **over}


def test_the_page_prints_the_header_the_rows_and_the_notes():
    html = template.render_html(doc())  # dispatched by the template name
    assert html == stock_template.render_html(doc())
    for text in ("Demo Distributors", "1 Demo Road", "GSTIN: 19DEMOB5678B1Z1", "Stock statement", "Company: Demo Cosmetics",
                 "Hair oil 100 ml", "120.00", "In stock", "Stock as recorded in Kartaa."):  # fmt: skip
        assert text in html
    assert LOGO_URL not in html and template.resources(doc()) == {}


def test_a_logo_prints_from_memory_only():
    d = doc(logo={"type": "image/png", "data": base64.b64encode(png()).decode()})
    assert LOGO_URL in template.render_html(d)
    assert list(template.resources(d)) == [LOGO_URL]
    with pytest.raises(ValueError):
        template.render_html(doc(logo={"type": "image/png", "data": base64.b64encode(b"not a png").decode()}))


def test_an_empty_list_says_so():
    assert "No products match." in template.render_html(doc(rows=[]))


@pytest.mark.parametrize("where", ["name", "row", "subtitle"])
def test_every_value_is_escaped(where):
    evil = '<img src="http://x/y"> =HYPERLINK("x")'
    d = doc()
    if where == "name":
        d["seller"] = {**d["seller"], "name": evil}
    elif where == "row":
        d["rows"] = [["DC-1", evil, "", "", "PCS", "", "1"]]
    else:
        d["subtitle"] = [evil]
    html = template.render_html(d)
    assert "<img" not in html and "&lt;img" in html


@pytest.mark.parametrize("bad", [
    {"columns": ["Code"]}, {"rows": [["only", "three", "cells"]]}, {"rows": [["x"] * 7] * 1001}, {"v": 2},
    {"rows": [["DC-1", 5, "", "", "PCS", "", "1"]]},
])
def test_a_malformed_input_is_refused(bad):
    with pytest.raises(ValueError):
        template.render_html(doc(**bad))


def test_a_thousand_rows_make_a_real_pdf():
    from renderer.handler import DenyAllFetcher, render_pdf  # needs WeasyPrint's native libraries (RENDERER_TASK)

    rows = [[f"DC-{n}", f"Product {n}", "Demo Cosmetics", "3305", "PCS", "120.00", str(n)] for n in range(1000)]
    pdf = render_pdf(template.render_html(doc(rows=rows)), DenyAllFetcher())
    assert pdf.startswith(b"%PDF")
