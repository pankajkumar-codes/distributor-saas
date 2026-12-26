import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { dayBefore, todayIst } from "../../src/format/dates";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const UNITS = "/api/v1/b/b-1/units";
const GST = "/api/v1/refdata/gst-rates";
const ONE = "/api/v1/b/b-1/products/p-1";
const RATES = `${ONE}/rates`;
const me = (role: string) => ({ status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role }] } });

const rate = (over: Record<string, unknown> = {}) => ({
  id: "r-1",
  rate: "12",
  valid_from: "2017-07-01",
  valid_until: "2025-09-22",
  voided: false,
  source: "manual",
  added_at: "2017-07-01T05:00:00Z",
  ...over,
});
const detail = (over: Record<string, unknown> = {}) => ({
  id: "p-1",
  code: "SOAP-1",
  name: "Neem soap",
  hsn: "3401",
  uqc: "NOS",
  sale_rate: "45.00",
  barcode: null,
  tax_category: "taxable",
  has_cess: false,
  status: "active",
  version: 3,
  in_use: true,
  rate_on: { rate: "18", rate_id: "r-2", valid_from: "2025-09-22" },
  warnings: [],
  rate_changed_within_warning_window: false,
  rates: [
    rate(),
    rate({ id: "r-2", rate: "18", valid_from: "2025-09-22", valid_until: null, source: "csv_import", added_at: "2025-09-22T20:00:00Z" }),
    rate({ id: "r-3", rate: "5", valid_from: "2025-01-01", valid_until: null, voided: true }),
  ],
  ...over,
});

let server: ReturnType<typeof fakeApi>;

beforeEach(() => {
  resetSessionForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(UNITS, { status: 200, body: [{ code: "NOS", name: "Numbers" }] });
  server.reply(GST, { status: 200, body: { on: todayIst(), rates: ["5", "18", "40"] } });
});
afterEach(() => vi.unstubAllGlobals());

async function open(role = "owner", product = detail()) {
  server.reply(ME, me(role));
  server.reply(ONE, { status: 200, body: product });
  window.history.replaceState(null, "", "/b/b-1/products/p-1");
  render(<App />);
  await screen.findByRole("heading", { name: "GST rate history" });
}
const table = () => within(screen.getByRole("heading", { name: "GST rate history" }).closest("section")!);
const rowOf = (text: string) => within(screen.getByRole("table")).getByText(text).closest("tr")!;
const posts = (path: string) => server.sent.filter((s) => s.path === path && s.method === "POST");

describe("the rate history", () => {
  it("shows each rate's last day, where it came from and when, and strikes out a voided rate", async () => {
    await open();
    expect(within(rowOf("12%")).getByText("21-Sep-2025")).toBeInTheDocument(); // the day before the next rate
    expect(within(rowOf("12%")).getByText("Typed in, 01-Jul-2017")).toBeInTheDocument();
    // Added at 20:00 UTC is 01:30 the next day in India.
    expect(within(rowOf("18%")).getByText("From a product file, 23-Sep-2025")).toBeInTheDocument();
    const voided = rowOf("5%");
    expect(voided.querySelector("s")).toHaveTextContent("5%");
    expect(within(voided).getByText("Voided")).toBeInTheDocument();
    expect(within(voided).queryByRole("button", { name: "Void" })).toBeNull();
    // #832: no "confirmed with CA" mark anywhere.
    expect(table().queryByText(/confirmed/i)).toBeNull();
    expect(screen.queryByRole("button", { name: /Mark confirmed|Unmark/ })).toBeNull();
    expect(screen.getByText(/This rate goes on your invoices and GST returns from that date/)).toBeInTheDocument();
    expect(screen.queryByText(/rate changed recently/)).toBeNull();
  });

  it("warns when the rate changed recently", async () => {
    await open("owner", detail({ rate_changed_within_warning_window: true }));
    expect(screen.getByText(/GST rate changed recently/)).toBeInTheDocument();
  });

  it("adds a rate from a date once per attempt, from the rates in force on that date", async () => {
    await open();
    server.reply(RATES, { status: 503 }, { status: 201, body: detail({ version: 4 }) });
    await screen.findByRole("option", { name: "40%" });
    fireEvent.change(screen.getByLabelText("New GST rate"), { target: { value: "40" } });
    fireEvent.click(screen.getByRole("button", { name: "Add rate" }));
    expect(await screen.findByText(/Something went wrong on our side/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add rate" }));
    await vi.waitFor(() => expect(posts(RATES)).toHaveLength(2));
    await vi.waitFor(() => expect(screen.getByLabelText("New GST rate")).toHaveValue(""));
    const [first, second] = posts(RATES);
    expect(first.body).toEqual({ rate: "40", valid_from: todayIst() });
    expect(second.headers.get("Idempotency-Key")).toBe(first.headers.get("Idempotency-Key"));

    server.reply(RATES, { status: 409, body: { error: { code: "rate_exists_on_date", message: "This product already has a rate from that date" } } });
    fireEvent.change(screen.getByLabelText("New GST rate"), { target: { value: "18" } });
    fireEvent.click(screen.getByRole("button", { name: "Add rate" }));
    expect(await screen.findByText("This product already has a rate from that date")).toBeInTheDocument();
    expect(posts(RATES)[2].headers.get("Idempotency-Key")).not.toBe(first.headers.get("Idempotency-Key"));
  });

  it("voids a rate with a reason, and shows why the last one can't be voided", async () => {
    await open();
    server.reply(`${RATES}/r-2/void`, { status: 409, body: { error: { code: "last_rate", message: "", fix: "Add the correct rate first, then void this one." } } });
    fireEvent.click(within(rowOf("18%")).getByRole("button", { name: "Void" }));
    fireEvent.change(screen.getByLabelText("Why is this rate wrong?"), { target: { value: " Wrong rate " } });
    fireEvent.click(screen.getByRole("button", { name: "Void rate" }));
    expect(await screen.findByText("Add the correct rate first, then void this one.")).toBeInTheDocument();
    expect(posts(`${RATES}/r-2/void`)[0].body).toEqual({ reason: "Wrong rate" });
  });

  it("lets a billing user add and void rates", async () => {
    await open("billing");
    expect(within(rowOf("12%")).getByRole("button", { name: "Void" })).toBeInTheDocument();
    expect(table().getByRole("button", { name: "Add rate" })).toBeInTheDocument();
  });

  it("is locked while the form above has unsaved edits", async () => {
    await open();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Neem bath soap" } });
    expect(screen.getByRole("button", { name: "Add rate" })).toBeDisabled();
    expect(within(rowOf("12%")).getByRole("button", { name: "Void" })).toBeDisabled();
    expect(screen.getByText("Save or undo your changes to the details above before changing rates.")).toBeInTheDocument();
  });
});

describe("dayBefore", () => {
  it("crosses months, years and leap days", () => {
    expect(dayBefore("2026-03-01")).toBe("2026-02-28");
    expect(dayBefore("2024-03-01")).toBe("2024-02-29");
    expect(dayBefore("2026-01-01")).toBe("2025-12-31");
    expect(dayBefore("soon")).toBe("soon");
  });
});

describe("a product that isn't taxable", () => {
  it("shows its old rate history without offering to add a rate", async () => {
    await open("owner", detail({ tax_category: "exempt", rate_on: null }));
    expect(screen.queryByRole("button", { name: "Add rate" })).toBeNull();
    expect(screen.queryByLabelText("New GST rate")).toBeNull();
    expect(within(rowOf("12%")).getByRole("button", { name: "Void" })).toBeInTheDocument();
    expect(server.paths()).not.toContain(GST);
  });
});
