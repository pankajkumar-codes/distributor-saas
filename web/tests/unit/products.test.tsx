import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { formatRate, formatRupees } from "../../src/format/money";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const LIST = "/api/v1/b/b-1/products";
const me = { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role: "owner" }] } };

const product = (over: Record<string, unknown> = {}) => ({
  id: "p-1",
  code: "SOAP-1",
  name: "Neem soap",
  hsn: "3401",
  uqc: "NOS",
  sale_rate: "1234567.50",
  barcode: null,
  tax_category: "taxable",
  has_cess: false,
  status: "active",
  version: 1,
  in_use: false,
  rate_on: { rate: "18", rate_id: "r-1", valid_from: "2025-09-22" },
  warnings: [],
  ...over,
});
const page = (items: unknown[], has_more = false) => ({ status: 200, body: { items, has_more } });

let server: ReturnType<typeof fakeApi>;

beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(ME, me);
});
afterEach(() => vi.unstubAllGlobals());

function open(path = "/b/b-1/products") {
  window.history.replaceState(null, "", path);
  render(<App />);
}

const queries = () =>
  server.sent.filter((s) => s.path === LIST).map((s) => Object.fromEntries(new URL(s.url).searchParams));

describe("the products list", () => {
  it("shows each product's rate and money from the server's strings, with chips", async () => {
    server.reply(LIST, page([product(), product({ id: "p-2", name: "Rose soap", hsn: null, rate_on: { rate: "5", rate_id: "r-2", valid_from: "2025-09-22" } })]));
    open();
    const row = (await screen.findByText("Neem soap")).closest("tr")!;
    expect(within(row).getByText("₹12,34,567.50")).toBeInTheDocument();
    expect(within(row).getByText("18%")).toBeInTheDocument();
    expect(within(row).getByText("—")).toBeInTheDocument(); // no MRP: a dash, never ₹0.00 (#398)
    const rose = screen.getByText("Rose soap").closest("tr")!;
    expect(within(rose).getByText("HSN missing")).toBeInTheDocument();
    expect(within(rose).queryByText(/confirmed/i)).toBeNull(); // no "confirmed with CA" mark (#832)
    expect(queries()[0]).toEqual({ status: "active", limit: "25", offset: "0" });
  });

  it("puts the columns in the agreed order and adds In stock, linked to the product's stock, only while stock is on (#800)", async () => {
    server.reply("/api/v1/b/b-1/profile", { status: 200, body: { stock_tracking: true, stock_since: "2026-11-01T09:00:00Z", version: 1 } });
    server.reply(LIST, page([product({ in_stock: "12.500" }), product({ id: "p-2", name: "Rose soap", in_stock: "-2.000" })]));
    open();
    const row = (await screen.findByText("Neem soap")).closest("tr")!;
    await vi.waitFor(() => expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Product", "HSN", "GST", "MRP", "Rate (excl. GST)", "In stock"]));
    expect(within(row).getByRole("link", { name: "12.5 NOS" })).toHaveAttribute("href", "/b/b-1/products/p-1#stock");
    expect(within(screen.getByText("Rose soap").closest("tr")!).getByRole("link", { name: "−2 NOS" })).toHaveClass("bad-text");
    fireEvent.click(screen.getByRole("button", { name: "In stock" }));
    await vi.waitFor(() => expect(queries().at(-1)).toMatchObject({ sort: "in_stock" }));
  });

  it("shows no In stock column while the business doesn't track stock, and leaves an old stock sort out (#800)", async () => {
    server.reply("/api/v1/b/b-1/profile", { status: 200, body: { stock_tracking: false, stock_since: null, version: 1 } });
    server.reply(LIST, page([product({ in_stock: null })]), page([product({ in_stock: null })]));
    open("/b/b-1/products?sort=in_stock");
    await screen.findByText("Neem soap");
    await vi.waitFor(() => expect(server.paths()).toContain("/api/v1/b/b-1/profile"));
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Product", "HSN", "GST", "MRP", "Rate (excl. GST)"]);
    expect(queries().at(-1)).not.toHaveProperty("sort");
  });

  it("opens the old Stock page's links on Products, with its Price needed view (#800)", async () => {
    server.reply(LIST, { status: 200, body: { items: [product({ price_needed: true })], has_more: false, rows: 1, counts: { all: 3, no_hsn: 0, price_needed: 1 } } });
    open("/b/b-1/stock?only=price_needed");
    await screen.findByText("Neem soap");
    expect(window.location.pathname).toBe("/b/b-1/products");
    expect(queries()[0]).toMatchObject({ filter: "price_needed" });
    expect(screen.getByRole("button", { name: /Price needed/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(screen.getByText("Neem soap").closest("tr")!).getByText("Price needed")).toBeInTheDocument();
  });

  it("shows the counts the server sends: beside the title, in the to-fix chips and in the pager (#737)", async () => {
    const items = [1, 2, 3, 4, 5].map((n) => product({ id: `p-${n}`, name: `Soap ${n}` }));
    server.reply(LIST, { status: 200, body: { items, has_more: true, rows: 9, counts: { all: 9, no_hsn: 1, price_needed: 0 } } });
    open();
    await screen.findByText("Soap 1");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Products9");
    expect(screen.getByRole("button", { name: /^HSN missing/ })).toHaveTextContent("HSN missing · 1");
    expect(screen.queryByRole("button", { name: /Rate not confirmed/ })).toBeNull(); // #832
    expect(screen.getByText("1–5 of 9 products")).toBeInTheDocument();
  });

  it("shows a product's MRP from the server's string (#398)", async () => {
    server.reply(LIST, page([product({ mrp: "60.50" })]));
    open();
    const row = (await screen.findByText("Neem soap")).closest("tr")!;
    expect(within(row).getByText("₹60.50")).toBeInTheDocument();
  });

  it("asks the server for each view chip, and keeps it in the URL", async () => {
    server.reply(LIST, page([]), page([]), page([]));
    open();
    await screen.findByText(/No products yet/);
    fireEvent.click(screen.getByRole("button", { name: "Archived" }));
    await vi.waitFor(() => expect(queries()).toHaveLength(2));
    expect(queries()[1]).toMatchObject({ status: "archived" });
    expect(window.location.search).toBe("?view=archived");
    fireEvent.click(screen.getByRole("button", { name: "HSN missing" }));
    await vi.waitFor(() => expect(queries()).toHaveLength(3));
    expect(queries()[2]).toMatchObject({ status: "active", filter: "no_hsn" });
    expect(window.location.search).toBe("?view=no_hsn");
    expect(screen.getByRole("button", { name: "HSN missing" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText("No products match.")).toBeInTheDocument();
  });

  it("has a breadcrumb and no page of its own to scroll (v16 head)", async () => {
    server.reply(LIST, page([]));
    open();
    await screen.findByText(/No products yet/);
    expect(within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByText("Products")).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "New product" })).toHaveAttribute("href", "/b/b-1/products/new");
    expect(screen.getByRole("link", { name: "Import from a file" })).toHaveAttribute("href", "/b/b-1/products/import");
  });

  it("opens on the filter a Home link names", async () => {
    server.reply(LIST, page([]));
    open("/b/b-1/products?filter=no_hsn");
    await screen.findByText("No products match.");
    expect(queries()[0]).toMatchObject({ filter: "no_hsn" });
    expect(screen.getByRole("button", { name: "HSN missing" })).toHaveAttribute("aria-pressed", "true");
  });

  it("opens an old 'Rate not confirmed' link on the whole list (#832)", async () => {
    server.reply(LIST, page([]));
    open("/b/b-1/products?filter=rate_unconfirmed");
    await screen.findByText(/No products yet/);
    expect(queries()[0]).not.toHaveProperty("filter");
    expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "true");
  });

  it("searches once typing pauses", async () => {
    server.reply(LIST, page([]), page([product()]));
    open();
    await screen.findByText(/No products yet/);
    fireEvent.change(screen.getByLabelText("Search by name, code or barcode"), { target: { value: "ne" } });
    fireEvent.change(screen.getByLabelText("Search by name, code or barcode"), { target: { value: " neem " } });
    expect(await screen.findByText("Neem soap")).toBeInTheDocument();
    expect(queries().map((q) => q.q)).toEqual([undefined, "neem"]);
  });

  it("pages 25 at a time with Previous and Next, and keeps the page in the URL", async () => {
    server.reply(LIST, page([product()], true), page([product({ id: "p-2", name: "Rose soap" })]), page([product()], true));
    open();
    await screen.findByText("Neem soap");
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Rose soap")).toBeInTheDocument();
    expect(screen.queryByText("Neem soap")).toBeNull(); // a page replaces the last one
    expect(queries()[1]).toMatchObject({ limit: "25", offset: "25" });
    expect(window.location.search).toBe("?page=2");
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(await screen.findByText("Neem soap")).toBeInTheDocument();
    expect(window.location.search).toBe("");
  });

  it("sorts the whole list from a heading: from page 5 back to page 1, then the other way round (#796)", async () => {
    server.reply(LIST, ...Array.from({ length: 6 }, () => page([product()], true)));
    open("/b/b-1/products?view=no_hsn&page=5&q=neem");
    await screen.findByText("Neem soap");
    expect(queries()[0]).toMatchObject({ offset: "100" });
    expect(queries()[0]).not.toHaveProperty("sort");
    fireEvent.click(screen.getByRole("button", { name: "Rate (excl. GST)" }));
    await vi.waitFor(() => expect(queries()).toHaveLength(2));
    expect(queries()[1]).toEqual({ status: "active", filter: "no_hsn", q: "neem", sort: "sale_rate", limit: "25", offset: "0" });
    expect(window.location.search).toBe("?view=no_hsn&q=neem&sort=sale_rate");
    expect(screen.getByRole("columnheader", { name: "Rate (excl. GST)" })).toHaveAttribute("aria-sort", "ascending");
    expect(screen.getByRole("columnheader", { name: "MRP" })).not.toHaveAttribute("aria-sort");
    fireEvent.click(screen.getByRole("button", { name: "Rate (excl. GST)" }));
    await vi.waitFor(() => expect(queries()[2]).toMatchObject({ sort: "-sale_rate", offset: "0" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" })); // the next page of the same order
    await vi.waitFor(() => expect(queries()[3]).toMatchObject({ sort: "-sale_rate", offset: "25" }));
    fireEvent.click(screen.getByRole("button", { name: "All" })); // another view keeps the sort
    await vi.waitFor(() => expect(queries()[4]).toEqual({ status: "active", q: "neem", sort: "-sale_rate", limit: "25", offset: "0" }));
    fireEvent.change(screen.getByLabelText("Search by name, code or barcode"), { target: { value: "rose" } }); // and so does a search
    await vi.waitFor(() => expect(queries()[5]).toMatchObject({ q: "rose", sort: "-sale_rate" }));
  });

  it("changes the rows per page, keeping the sort, search and view, from page 1 (#795)", async () => {
    server.reply(LIST, page([product()], true), page([product()], true));
    open("/b/b-1/products?view=no_hsn&page=3&q=neem&sort=-mrp");
    await screen.findByText("Neem soap");
    const size = screen.getByLabelText("Rows per page");
    expect(within(size).getAllByRole("option").map((o) => o.textContent)).toEqual(["10", "25", "50", "100"]);
    expect(size).toHaveValue("25");
    fireEvent.change(size, { target: { value: "50" } });
    await vi.waitFor(() => expect(queries()[1]).toEqual({ status: "active", filter: "no_hsn", q: "neem", sort: "-mrp", limit: "50", offset: "0" }));
    expect(window.location.search).toBe("?view=no_hsn&q=neem&sort=-mrp&per=50");
  });

  it("ignores a sort or a page size in the address that it doesn't know", async () => {
    server.reply(LIST, page([product()]));
    open("/b/b-1/products?sort=cost&per=7");
    await screen.findByText("Neem soap");
    expect(queries()[0]).toEqual({ status: "active", limit: "25", offset: "0" });
  });

  it("goes back to the first page when the search changes", async () => {
    server.reply(LIST, page([product()]), page([product()]));
    open("/b/b-1/products?page=3");
    await screen.findByText("Neem soap");
    expect(queries()[0]).toMatchObject({ offset: "50" });
    fireEvent.change(screen.getByLabelText("Search by name, code or barcode"), { target: { value: "neem" } });
    await vi.waitFor(() => expect(window.location.search).toBe("?q=neem"));
  });

  it("puts the URL's search back in the box when the URL changes", async () => {
    server.reply(LIST, page([product()]), page([]));
    open("/b/b-1/products?q=neem");
    await screen.findByText("Neem soap");
    act(() => {
      window.history.pushState(null, "", "/b/b-1/products?q=rose");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    await vi.waitFor(() => expect(screen.getByLabelText("Search by name, code or barcode")).toHaveValue("rose"));
  });

  it("is NotFound for another business, without asking the server", async () => {
    open("/b/b-9/products");
    expect(await screen.findByText(/couldn't find that page/i)).toBeInTheDocument();
    expect(server.paths()).not.toContain("/api/v1/b/b-9/products");
  });
});

describe("money and rates from strings", () => {
  it("groups the Indian way without passing through a float", () => {
    expect(formatRupees("0")).toBe("₹0.00");
    expect(formatRupees("999.5")).toBe("₹999.50");
    expect(formatRupees("1000")).toBe("₹1,000.00");
    expect(formatRupees("123456.78")).toBe("₹1,23,456.78");
    expect(formatRupees("98765432109876543.21")).toBe("₹98,76,54,32,10,98,76,543.21"); // past Number's precision
    expect(formatRupees("0012.10")).toBe("₹12.10");
    expect(formatRupees("-50")).toBe("-₹50.00");
    expect(formatRupees("-0.00")).toBe("₹0.00"); // no "minus zero"
    expect(formatRupees("12.345")).toBe("12.345"); // would need rounding: shown as sent
    expect(formatRupees("12.3400")).toBe("₹12.34");
    expect(formatRupees("abc")).toBe("abc");
  });

  it("shows a rate as a percentage", () => {
    expect(formatRate("18")).toBe("18%");
    expect(formatRate("0.25")).toBe("0.25%");
  });
});
