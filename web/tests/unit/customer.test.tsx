import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../../src/App";
import { resetSessionForTests } from "../../src/auth/session";
import { resetFormKeysForTests } from "../../src/kit/formKey";
import { NO_ADDRESS } from "../../src/kit/AddressFields";
import { changedKeys, patchBody, rebase, type Values } from "../../src/screens/customers/CustomerPage";
import { fakeApi } from "./fakeApi";

const REFRESH = "/api/v1/auth/refresh";
const ME = "/api/v1/me/businesses";
const STATES = "/api/v1/refdata/state-codes";
const LIST = "/api/v1/b/b-1/customers";
const ONE = "/api/v1/b/b-1/customers/c-1";
const me = { status: 200, body: { businesses: [{ business_id: "b-1", display_name: "Vashi Essentials", gstin: null, role: "owner" }] } };
const states = { status: 200, body: { on: "2026-11-02", states: [{ code: "19", name: "West Bengal" }, { code: "27", name: "Maharashtra" }] } };

const address = (over: Record<string, unknown> = {}) => ({ line1: "4 Park Street", line2: null, city: "Kolkata", pin: "700016", state_code: "19", ...over });
const detail = (over: Record<string, unknown> = {}) => ({
  id: "c-1",
  name: "Sharma Traders",
  gstin: "19AAAAA0000A1Z5",
  gstin_state_code: "19",
  billing: address(),
  delivery_same_as_billing: true,
  delivery: null,
  credit_days: 30,
  buyer_kind: "regular",
  status: "active",
  version: 3,
  in_use: false,
  warnings: [],
  ...over,
});

let server: ReturnType<typeof fakeApi>;

beforeEach(() => {
  resetSessionForTests();
  resetFormKeysForTests();
  server = fakeApi();
  server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
  server.reply(ME, me);
  server.reply(STATES, states);
});
afterEach(() => vi.unstubAllGlobals());

function open(path: string) {
  window.history.replaceState(null, "", path);
  render(<App />);
}
const group = (name: string) => within(screen.getByRole("group", { name }));
const type = (label: string, value: string, scope: Pick<typeof screen, "getByLabelText"> = screen) => fireEvent.change(scope.getByLabelText(label), { target: { value } });
const sent = (path: string, method: string) => server.sent.filter((s) => s.path === path && s.method === method);

const billingState = () => type("State", "19", group("Billing address"));

describe("an SEZ or deemed-export buyer (#868)", () => {
  it("can be marked, says invoices to them are stopped, and sends only that change", async () => {
    server.reply(`GET ${ONE}`, { status: 200, body: detail() });
    open("/b/b-1/customers/c-1");
    const kind = await screen.findByLabelText("Type of buyer");
    expect(kind).toHaveValue("");
    expect(screen.queryByText(/Kartaa can't invoice this buyer yet/)).toBeNull();
    fireEvent.change(kind, { target: { value: "sez" } });
    expect(screen.getByText(/Kartaa can't invoice this buyer yet/)).toBeInTheDocument();
    server.reply(`PATCH ${ONE}`, { status: 200, body: detail({ buyer_kind: "sez", version: 4 }) });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await vi.waitFor(() => expect(sent(ONE, "PATCH")).toHaveLength(1));
    expect(sent(ONE, "PATCH")[0].body).toEqual({ buyer_kind: "sez" });
  });

  it("goes back to a regular buyer as regular", () => {
    const from: Values = { name: "S", gstin: "19AAAAA0000A1Z5", credit_days: "0", buyer_kind: "deemed_export", same: true, billing: NO_ADDRESS, delivery: NO_ADDRESS };
    expect(patchBody(from, { ...from, buyer_kind: "" })).toEqual({ buyer_kind: "regular" });
  });
});

describe("a new customer", () => {
  it("is created once per form, with delivery null when it's the billing address", async () => {
    open("/b/b-1/customers/new");
    await screen.findByRole("option", { name: "West Bengal (19)" });
    server.reply(LIST, { status: 503 }, { status: 201, body: detail({ version: 1 }) });
    server.reply(`GET ${LIST}`, { status: 200, body: { items: [detail({ version: 1 })], has_more: false } });
    type("Name", " Sharma Traders ");
    type("GSTIN (optional)", "19AAAAA0000A1Z5");
    type("Address line 1", "4 Park Street");
    type("PIN code", "700016");
    type("Credit days", "30");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await screen.findByText(/Something went wrong on our side/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await screen.findByRole("heading", { name: "Customers" })).toBeInTheDocument(); // lands on the list
    expect(window.location.pathname).toBe("/b/b-1/customers");
    expect(screen.getByText("Added Sharma Traders.")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Sharma Traders" })).toHaveAttribute("href", "/b/b-1/customers/c-1");
    const [first, second] = sent(LIST, "POST");
    expect(second.headers.get("Idempotency-Key")).toBe(first.headers.get("Idempotency-Key"));
    expect(first.body).toEqual({
      name: "Sharma Traders",
      gstin: "19AAAAA0000A1Z5",
      billing: { line1: "4 Park Street", line2: null, city: null, pin: "700016", state_code: null },
      delivery_same_as_billing: true,
      delivery: null,
      credit_days: 30,
      buyer_kind: "regular",
    });
  });

  it("sends one request however fast Add customer is pressed twice, and keeps the button off meanwhile", async () => {
    open("/b/b-1/customers/new");
    await screen.findByRole("option", { name: "West Bengal (19)" });
    let release = () => {};
    const held = new Promise<void>((r) => (release = r));
    server.reply(LIST, { status: 201, body: detail({ version: 1 }), wait: held });
    server.reply(`GET ${LIST}`, { status: 200, body: { items: [detail({ version: 1 })], has_more: false } });
    type("Name", "Sharma Traders");
    billingState();
    type("Credit days", "30");
    const button = screen.getByRole("button", { name: "Add customer" });
    fireEvent.click(button);
    fireEvent.click(button); // the second press lands before the page has redrawn
    expect(screen.getByRole("button", { name: "Add customer" })).toBeDisabled();
    release();
    expect(await screen.findByText("Added Sharma Traders.")).toBeInTheDocument();
    expect(sent(LIST, "POST")).toHaveLength(1);
  });

  it("after a failed save, a quick double press sends one more request with the same key", async () => {
    open("/b/b-1/customers/new");
    await screen.findByRole("option", { name: "West Bengal (19)" });
    let release = () => {};
    const held = new Promise<void>((r) => (release = r));
    server.reply(LIST, { status: 503 }, { status: 201, body: detail({ version: 1 }), wait: held });
    server.reply(`GET ${LIST}`, { status: 200, body: { items: [detail({ version: 1 })], has_more: false } });
    type("Name", "Sharma Traders");
    billingState();
    type("Credit days", "30");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await screen.findByText(/Something went wrong on our side/)).toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Add customer" });
    fireEvent.click(button);
    fireEvent.click(button);
    release();
    expect(await screen.findByText("Added Sharma Traders.")).toBeInTheDocument();
    const posts = sent(LIST, "POST");
    expect(posts).toHaveLength(2); // the failed one and one retry, not three
    expect(posts[1].headers.get("Idempotency-Key")).toBe(posts[0].headers.get("Idempotency-Key"));
  });

  it("starts a fresh key when the server says the key belonged to a different request", async () => {
    open("/b/b-1/customers/new");
    await screen.findByRole("option", { name: "West Bengal (19)" });
    const mismatch = { status: 409, body: { error: { code: "idempotency_mismatch", message: "This Idempotency-Key was already used for a different request" } } };
    server.reply(LIST, mismatch, { status: 201, body: detail({ version: 1 }) });
    server.reply(`GET ${LIST}`, { status: 200, body: { items: [detail({ version: 1 })], has_more: false } });
    type("Name", "Sharma Traders");
    billingState();
    type("Credit days", "30");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    await vi.waitFor(() => expect(sent(LIST, "POST")).toHaveLength(1));
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await screen.findByText("Added Sharma Traders.")).toBeInTheDocument();
    const [first, second] = sent(LIST, "POST");
    expect(second.headers.get("Idempotency-Key")).not.toBe(first.headers.get("Idempotency-Key"));
  });

  it("uses the same key when the page is rebuilt while the first save is still running", async () => {
    window.history.replaceState(null, "", "/b/b-1/customers/new");
    const first = render(<App />);
    await screen.findByRole("option", { name: "West Bengal (19)" });
    server.reply(LIST, { status: 201, body: detail({ version: 1 }), wait: new Promise<void>(() => {}) }, { status: 201, body: detail({ version: 1 }) });
    server.reply(`GET ${LIST}`, { status: 200, body: { items: [detail({ version: 1 })], has_more: false } });
    type("Name", "Sharma Traders");
    billingState();
    type("Credit days", "30");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    first.unmount(); // the page is rebuilt: its own memory of the key is gone
    server.reply(REFRESH, { status: 200, body: { access_token: "t", expires_in: 3600 } });
    server.reply(ME, me);
    server.reply(STATES, states);
    render(<App />);
    await screen.findByRole("option", { name: "West Bengal (19)" });
    type("Name", "Sharma Traders");
    billingState();
    type("Credit days", "30");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await screen.findByText("Added Sharma Traders.")).toBeInTheDocument();
    const [one, two] = sent(LIST, "POST");
    expect(two.headers.get("Idempotency-Key")).toBe(one.headers.get("Idempotency-Key"));
  });

  it("sends a delivery address when it differs, and shows the server's words on the field it names", async () => {
    open("/b/b-1/customers/new");
    await screen.findByRole("option", { name: "West Bengal (19)" });
    // One page (#837): the delivery address is below the billing address, ticked to the billing address by default.
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.getByRole("checkbox", { name: "Deliver to the billing address" })).toBeChecked();
    type("Name", "Asha Stores");
    billingState();
    fireEvent.click(screen.getByRole("checkbox", { name: "Deliver to the billing address" }));
    type("City or town", "Pune", group("Delivery address"));
    type("State", "27", group("Delivery address"));
    server.reply(LIST, { status: 422, body: { error: { code: "pin_invalid", message: "A PIN code is 6 digits and doesn't start with 0", field: "delivery.pin" } } });
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await group("Delivery address").findByText("A PIN code is 6 digits and doesn't start with 0")).toBeInTheDocument();
    expect(group("Delivery address").getByLabelText("PIN code")).toHaveAttribute("aria-invalid", "true");
    expect(sent(LIST, "POST")[0].body).toMatchObject({
      gstin: null,
      delivery_same_as_billing: false,
      delivery: { line1: null, line2: null, city: "Pune", pin: null, state_code: "27" },
    });
  });

  it("marks the required fields, and one press shows every missing one at once and goes to the first (#837)", async () => {
    open("/b/b-1/customers/new");
    await screen.findByRole("option", { name: "West Bengal (19)" });
    expect(screen.getByText("Fields marked * are required.")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toBeRequired();
    expect(group("Billing address").getByLabelText("State")).toBeRequired(); // no GSTIN yet to give the state
    expect(screen.getByLabelText("GSTIN (optional)")).not.toBeRequired();
    fireEvent.click(screen.getByRole("checkbox", { name: "Deliver to the billing address" }));
    type("Credit days", "x");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(screen.getByText("Enter the customer's name.")).toBeInTheDocument();
    expect(screen.getByText("Choose the state, or enter the GSTIN.")).toBeInTheDocument();
    expect(screen.getByText("Use a whole number of days, such as 0 or 30.")).toBeInTheDocument();
    expect(group("Delivery address").getByText("Choose the state.")).toBeInTheDocument();
    expect(sent(LIST, "POST")).toHaveLength(0);
    await vi.waitFor(() => expect(screen.getByLabelText("Name")).toHaveFocus());
    type("GSTIN (optional)", "19AAAAA0000A1Z5");
    expect(screen.queryByText("Choose the state, or enter the GSTIN.")).toBeNull(); // the GSTIN gives the state
    expect(group("Billing address").getByLabelText("State")).not.toBeRequired();
  });

  it("shows every problem the server names at once, each on its field (#837)", async () => {
    open("/b/b-1/customers/new");
    await screen.findByRole("option", { name: "West Bengal (19)" });
    type("Name", "Asha Stores");
    billingState();
    server.reply(LIST, { status: 422, body: { error: { code: "text_invalid", message: "Remove line breaks", field: "billing.line1", errors: [
      { code: "text_invalid", message: "Remove line breaks", field: "billing.line1" },
      { code: "pin_invalid", message: "A PIN code is 6 digits and doesn't start with 0", field: "billing.pin" },
    ] } } });
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await screen.findByText("Remove line breaks")).toBeInTheDocument();
    expect(screen.getByText("A PIN code is 6 digits and doesn't start with 0")).toBeInTheDocument();
    await vi.waitFor(() => expect(group("Billing address").getByLabelText("Address line 1")).toHaveFocus());
  });

  it("shows a GSTIN error in the server's words, and refuses credit days that aren't a whole number without asking", async () => {
    open("/b/b-1/customers/new");
    await screen.findByRole("option", { name: "West Bengal (19)" });
    type("Credit days", "30.5");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(screen.getByText("Use a whole number of days, such as 0 or 30.")).toBeInTheDocument();
    expect(sent(LIST, "POST")).toHaveLength(0);
    server.reply(LIST, { status: 422, body: { error: { code: "gstin_invalid", message: "GSTIN has 14 characters; it needs 15", field: "gstin" } } });
    type("Credit days", "0");
    type("Name", "Asha Stores");
    type("GSTIN (optional)", "19AAAAA0000A1Z");
    fireEvent.click(screen.getByRole("button", { name: "Add customer" }));
    expect(await screen.findByText("GSTIN has 14 characters; it needs 15")).toBeInTheDocument();
    expect(screen.getByLabelText("GSTIN (optional)")).toHaveAttribute("aria-invalid", "true");
  });
});

describe("editing a customer", () => {
  it("sends only what changed, an address whole, with the version it was opened at", async () => {
    server.reply(ONE, { status: 200, body: detail() });
    open("/b/b-1/customers/c-1");
    await screen.findByRole("heading", { name: "Sharma Traders" });
    server.reply(ONE, { status: 200, body: detail({ version: 4, billing: address({ city: "Howrah" }) }) });
    type("City or town", "Howrah");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Saved\. Invoices already finalized keep/)).toBeInTheDocument();
    const [patch] = sent(ONE, "PATCH");
    expect(patch.body).toEqual({ billing: { line1: "4 Park Street", line2: null, city: "Howrah", pin: "700016", state_code: "19" } });
    expect(patch.headers.get("If-Match")).toBe("3");
  });

  it("after someone else saved first, keeps both people's changes to different fields", async () => {
    server.reply(ONE, { status: 200, body: detail() });
    open("/b/b-1/customers/c-1");
    await screen.findByRole("heading", { name: "Sharma Traders" });
    server.reply(
      ONE,
      { status: 409, body: { error: { code: "stale_record", message: "Someone changed this customer since you opened it" } } },
      { status: 200, body: detail({ credit_days: 45, version: 4 }) },
      { status: 200, body: detail({ name: "Sharma & Sons", credit_days: 45, version: 5 }) },
    );
    type("Name", "Sharma & Sons");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Someone changed this customer since you opened it/)).toBeInTheDocument();
    expect(await screen.findByText("Someone else changed this.")).toBeInTheDocument();
    expect(screen.getByLabelText("Credit days")).toHaveValue("45");
    expect(screen.getByLabelText("Name")).toHaveValue("Sharma & Sons");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText(/Saved\./);
    const patches = sent(ONE, "PATCH");
    expect(patches[1].headers.get("If-Match")).toBe("4");
    expect(patches[1].body).toEqual({ name: "Sharma & Sons" });
  });

  it("shows the server's warnings beside the field they name", async () => {
    server.reply(ONE, {
      status: 200,
      body: detail({ warnings: [{ code: "billing_state_differs", field: "billing.state_code", message: "The billing state isn't the GSTIN's state. Place of supply follows the GSTIN" }] }),
    });
    open("/b/b-1/customers/c-1");
    expect(await screen.findByText(/Place of supply follows the GSTIN/)).toBeInTheDocument();
  });

  it("won't archive over unsaved edits, and deletes an unused customer only after asking", async () => {
    server.reply(ONE, { status: 200, body: detail() }, { status: 204 });
    server.reply(LIST, { status: 200, body: { items: [], has_more: false } });
    open("/b/b-1/customers/c-1");
    await screen.findByRole("heading", { name: "Sharma Traders" });
    type("Credit days", "60");
    expect(screen.getByRole("button", { name: "Archive" })).toBeDisabled();
    type("Credit days", "30");
    expect(screen.getByRole("button", { name: "Archive" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete" }));
    await screen.findByRole("heading", { name: "Customers" });
    expect(sent(ONE, "DELETE")[0].headers.get("If-Match")).toBe("3");
  });

  it("shows an error with Try again, not an empty form, when loading fails", async () => {
    server.reply(ONE, { status: 500 }, { status: 500 }, { status: 500 }, { status: 200, body: detail() });
    open("/b/b-1/customers/c-1");
    expect(await screen.findByText(/We couldn't load this customer/, {}, { timeout: 8000 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Sharma Traders" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeInTheDocument();
  }, 12000);

  it("shows the server's words when it refuses the delete", async () => {
    server.reply(
      ONE,
      { status: 200, body: detail() },
      { status: 409, body: { error: { code: "customer_in_use", message: "This customer is on an invoice, so it can't be deleted. Archive it instead." } } },
    );
    open("/b/b-1/customers/c-1");
    await screen.findByRole("heading", { name: "Sharma Traders" });
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete" }));
    expect(await screen.findByText(/can't be deleted. Archive it instead/)).toBeInTheDocument();
  });

  it("doesn't offer Delete for a customer on invoices", async () => {
    server.reply(ONE, { status: 200, body: detail({ in_use: true }) });
    open("/b/b-1/customers/c-1");
    await screen.findByRole("heading", { name: "Sharma Traders" });
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    expect(screen.getByText(/can be archived but not deleted/)).toBeInTheDocument();
  });
});

describe("helpers", () => {
  const a = { line1: "4 Park Street", line2: "", city: "Kolkata", pin: "700016", state_code: "19" };
  const v: Values = { name: "S", gstin: "", credit_days: "30", buyer_kind: "", same: true, billing: a, delivery: { ...a, line1: "" } };

  it("treats an address as one field, and ignores the delivery address while it's the billing one", () => {
    expect(changedKeys(v, { ...v, name: " S " })).toEqual([]);
    expect(changedKeys(v, { ...v, delivery: { ...a, city: "Pune" } })).toEqual([]);
    expect(changedKeys(v, { ...v, billing: { ...a, pin: "700017" } })).toEqual(["billing"]);
  });

  it("sends delivery whole when it stops being the billing address, and nothing of it when it starts", () => {
    const apart = { ...v, same: false, delivery: { ...a, city: "Pune" } };
    expect(patchBody(v, apart)).toEqual({
      delivery_same_as_billing: false,
      delivery: { line1: "4 Park Street", line2: null, city: "Pune", pin: "700016", state_code: "19" },
    });
    expect(patchBody(apart, { ...apart, same: true })).toEqual({ delivery_same_as_billing: true });
    expect(patchBody(v, { ...v, gstin: " ", credit_days: "45" })).toEqual({ credit_days: 45 });
  });

  it("rebases the user's edits onto a newer version", () => {
    expect(rebase(v, { ...v, credit_days: "45" }, { ...v, name: "T" })).toEqual({ ...v, name: "T", credit_days: "45" });
  });
});
